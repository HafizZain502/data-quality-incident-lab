"""The headline demonstration, asserted against values typed in by hand."""
from dqlab.engine import Engine
from dqlab.runner import run_scenario
from dqlab.scenarios import load_scenario

from helpers import DATE, full_day, marker_event, partition_event, rows, tick_event

INC = "DQ-daily_sales-20261116-01"


def by_label(result):
    return {s["local_label"]: s for s in result["steps"]}


def test_headline_demo_from_sample_files():
    steps = by_label(run_scenario(load_scenario("missing_region_west")))

    s = steps["06:14 EST"]["state"]
    assert (s["status"], s["incidents_opened"], s["alerts_sent"]) == ("pending", 0, 0)

    s = steps["06:15 EST"]["state"]
    assert s["status"] == "incident_open"
    assert s["open_incident_id"] == INC
    assert s["causes"] == ["partition_missing:west"]
    assert (s["incidents_opened"], s["alerts_sent"]) == (1, 1)
    assert [r for r, v in s["regions"].items() if v["present"]] == ["east", "north", "south"]

    s = steps["06:20 EST"]["state"]  # repeat marker: same incident, no second alert
    assert (s["open_incident_id"], s["incidents_opened"], s["alerts_sent"]) == (INC, 1, 1)

    s = steps["06:22 EST"]["state"]  # all four present but west has 56 of 80 rows
    assert s["status"] == "incident_open"
    assert s["regions"]["west"] == {**s["regions"]["west"], "present": True, "rows": 56, "expected_rows": 80}
    assert s["causes"] == ["row_count_mismatch:west", "reconciliation_out_of_tolerance:west"]
    assert s["alerts_sent"] == 1

    s = steps["06:25 EST"]["state"]
    assert s["status"] == "healthy" and s["open_incident_id"] is None
    assert (s["incidents_opened"], s["alerts_sent"]) == (1, 2)
    assert [a["kind"] for a in s["alerts"]] == ["opened", "resolved"]
    assert s["incidents"][0]["resolved_at"] == "2026-11-17T11:25:00Z"
    assert sum(v["rows"] for v in s["regions"].values()) == 395


def test_headline_demo_with_hand_made_rows():
    """Same story with two-row partitions written in the test itself."""
    evs = [e for e in full_day() if e.get("region") != "west"]
    evs += [
        tick_event("2026-11-17T11:14:00Z", "t1"),
        marker_event("2026-11-17T11:15:00Z", "k1"),
        marker_event("2026-11-17T11:20:00Z", "k2"),
        partition_event("west", rows("west", [1234, 1]), "2026-11-17T11:25:00Z", "p-west-retry", load="b"),
    ]
    eng = Engine()
    results = {b.received_at: b for b in eng.ingest(evs)}
    assert results["2026-11-17T11:14:00Z"].snapshots[DATE]["status"] == "pending"
    opened = results["2026-11-17T11:15:00Z"].actions
    assert opened == [{"business_date": DATE, "action": "opened", "incident_id": INC,
                       "causes": ["partition_missing:west"], "alert_sent": True}]
    assert results["2026-11-17T11:20:00Z"].actions[0]["action"] == "still_open"
    assert results["2026-11-17T11:20:00Z"].actions[0]["alert_sent"] is False
    assert results["2026-11-17T11:25:00Z"].actions[0]["action"] == "resolved"
    assert eng.conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 2
    assert eng.conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 1


def test_recovery_needs_matching_counts_not_just_presence():
    evs = [e for e in full_day() if e.get("region") != "west"]
    evs += [
        marker_event("2026-11-17T11:15:00Z", "k1"),
        partition_event("west", rows("west", [1234]), "2026-11-17T11:22:00Z", "p-west-1", load="b"),
    ]
    eng = Engine()
    eng.ingest(evs)
    snap = eng.snapshot(DATE)
    assert all(v["present"] for v in snap["regions"].values())
    assert snap["status"] == "incident_open"
    assert snap["causes"][0] == "row_count_mismatch:west"


def test_contrast_four_regions_present_but_east_has_one_row_of_100():
    steps = by_label(run_scenario(load_scenario("low_row_count")))
    s = steps["06:15 EST"]["state"]
    assert s["checks"]["partition_presence"]["status"] == "pass"
    assert s["checks"]["source_counts"]["mismatches"] == [{"region": "east", "expected_rows": 100, "actual_rows": 1}]
    assert s["status"] == "incident_open"
    assert steps["06:25 EST"]["state"]["status"] == "healthy"
    assert steps["06:26 EST"]["state"]["alerts_sent"] == 2  # retry marker adds nothing


def test_zero_activity_day_is_healthy_without_an_incident():
    result = run_scenario(load_scenario("zero_activity_day"))
    final = result["steps"][-1]["state"]
    assert final["status"] == "healthy"
    assert final["incidents_opened"] == 0 and final["alerts_sent"] == 0
    assert all(v["present"] and v["rows"] == 0 and v["expected_rows"] == 0 for v in final["regions"].values())


def test_unavailable_manifest_blocks_a_healthy_verdict():
    steps = by_label(run_scenario(load_scenario("manifest_unavailable")))
    s = steps["06:15 EST"]["state"]
    assert s["causes"] == ["manifest_unavailable"]
    assert s["checks"]["source_counts"]["status"] == "not_run"
    assert s["checks"]["reconciliation"]["status"] == "not_run"
    assert steps["06:30 EST"]["state"]["alerts_sent"] == 1
    assert steps["06:40 EST"]["state"]["status"] == "healthy"


def test_pause_then_retry():
    steps = by_label(run_scenario(load_scenario("pause_retry")))
    assert steps["06:14 EST"]["state"]["status"] == "pending"
    assert steps["06:16 EST"]["state"]["causes"] == ["freshness_missed"]
    assert steps["06:20 EST"]["state"]["alerts_sent"] == 1
    assert steps["06:30 EST"]["state"]["status"] == "healthy"
    assert steps["06:30 EST"]["state"]["incidents"][0]["incident_id"] == INC


def test_dst_deadlines_in_scenarios():
    spring = by_label(run_scenario(load_scenario("dst_spring_forward")))
    assert spring["06:14 EDT"]["received_at_utc"] == "2026-03-08T10:14:00Z"
    assert spring["06:14 EDT"]["state"]["status"] == "pending"
    assert spring["06:16 EDT"]["state"]["open_incident_id"] == "DQ-daily_sales-20260307-01"
    fall = by_label(run_scenario(load_scenario("dst_fall_back")))
    assert fall["06:16 EST"]["received_at_utc"] == "2026-11-01T11:16:00Z"
    assert fall["06:16 EST"]["state"]["causes"] == ["freshness_missed"]


def test_every_scenario_matches_its_hand_written_checkpoints():
    from dqlab.runner import checkpoint_mismatches
    from dqlab.scenarios import scenario_ids

    ids = scenario_ids()
    assert len(ids) == 13
    for sid in ids:
        sc = load_scenario(sid)
        assert checkpoint_mismatches(run_scenario(sc), sc["checkpoints"]) == [], sid
