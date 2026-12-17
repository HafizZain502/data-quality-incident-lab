import itertools

import pytest

from dqlab.engine import Engine
from dqlab.scenarios import load_scenario

from helpers import DATE, full_day, marker_event, partition_event, rows


def test_out_of_order_lines_in_one_delivery_are_applied_in_emitted_order():
    sc = load_scenario("out_of_order_batch")
    batch = [e for e in sc["events"] if e["received_at"] == "2026-11-17T11:10:00Z"]
    assert [e["type"] for e in batch] == ["success_marker", "partition_loaded"]  # file order
    eng = Engine()
    eng.ingest(sc["events"])
    snap = eng.snapshot(DATE)
    assert snap["status"] == "healthy" and snap["incidents_opened"] == 0


def test_naive_arrival_order_would_raise_a_false_incident():
    """Contrast: treat each line as its own delivery in file order."""
    sc = load_scenario("out_of_order_batch")
    naive = []
    for i, e in enumerate(sc["events"]):
        e = dict(e)
        e["received_at"] = f"2026-11-17T11:10:{i:02d}Z" if e["received_at"] == "2026-11-17T11:10:00Z" else e["received_at"]
        e["emitted_at"] = e["received_at"]
        naive.append(e)
    eng = Engine()
    eng.ingest(naive)
    assert eng.snapshot(DATE)["incidents_opened"] == 1


def test_shuffled_input_gives_the_same_result():
    base = full_day() + [marker_event("2026-11-17T11:05:00Z", "k1")]
    for i, e in enumerate(base):
        e["received_at"] = "2026-11-17T11:05:00Z"
        e["emitted_at"] = f"2026-11-17T10:5{i}:00Z"
    outcomes = set()
    for perm in itertools.islice(itertools.permutations(base), 0, 720, 37):
        eng = Engine()
        eng.ingest(list(perm))
        snap = eng.snapshot(DATE)
        outcomes.add((snap["status"], snap["incidents_opened"], snap["alerts_sent"]))
    assert outcomes == {("healthy", 0, 0)}


def test_late_row_goes_to_its_local_business_date():
    sc = load_scenario("late_event_timezone")
    late = next(e for e in sc["events"] if e["type"] == "late_rows")
    assert late["rows"][0]["order_ts_utc"] == "2026-11-17T04:58:30Z"
    eng = Engine()
    eng.ingest(sc["events"])
    assert [r[0] for r in eng.conn.execute("SELECT business_date FROM tracked_dates")] == ["2026-11-16"]
    assert eng.conn.execute(
        "SELECT business_date FROM sales WHERE order_id = 'E-20261116-0100'").fetchone()[0] == "2026-11-16"
    assert eng.snapshot(DATE)["regions"]["east"]["rows"] == 100


def test_late_row_without_timestamp_is_rejected():
    eng = Engine()
    with pytest.raises(ValueError):
        eng.ingest([{"event_id": "l1", "type": "late_rows", "received_at": "2026-11-17T11:00:00Z",
                     "load_id": "late", "rows": [{"order_id": "X", "region": "east", "amount_cents": 1}]}])


def test_delivery_time_cannot_go_backwards_between_calls():
    eng = Engine()
    eng.ingest([marker_event("2026-11-17T11:15:00Z", "k1")])
    with pytest.raises(ValueError):
        eng.ingest([partition_event("east", rows("east", [1]), "2026-11-17T11:00:00Z", "p-old")])


def test_unknown_event_type_is_rejected():
    with pytest.raises(ValueError):
        Engine().ingest([{"event_id": "x", "type": "slack_message", "received_at": "2026-11-17T11:00:00Z"}])
