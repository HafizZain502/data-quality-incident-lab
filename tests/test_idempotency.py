from dqlab.engine import Engine
from dqlab.scenarios import load_scenario

from helpers import DATE, full_day, marker_event, partition_event, rows


def demo_events():
    return load_scenario("missing_region_west")["events"]


def table(eng, sql):
    return [tuple(r) for r in eng.conn.execute(sql)]


def test_replaying_the_whole_log_changes_nothing():
    eng = Engine()
    eng.ingest(demo_events())
    before = (table(eng, "SELECT * FROM incidents"), table(eng, "SELECT * FROM alerts"),
              table(eng, "SELECT COUNT(*) FROM sales"))
    again = eng.ingest(demo_events())
    assert again[0].events == [] and len(again[0].skipped_event_ids) == len(demo_events())
    after = (table(eng, "SELECT * FROM incidents"), table(eng, "SELECT * FROM alerts"),
             table(eng, "SELECT COUNT(*) FROM sales"))
    assert before == after
    assert after[2] == [(395,)]


def test_fresh_runs_produce_identical_ids_and_alerts():
    a, b = Engine(), Engine()
    a.ingest(demo_events())
    b.ingest(demo_events())
    assert table(a, "SELECT * FROM alerts") == table(b, "SELECT * FROM alerts")
    assert table(a, "SELECT incident_id FROM incidents") == [("DQ-daily_sales-20261116-01",)]


def test_persisted_database_survives_restart_and_replay(tmp_path):
    db = tmp_path / "monitor.sqlite"
    first = Engine(db_path=str(db))
    first.ingest(demo_events())
    first.conn.close()
    second = Engine(db_path=str(db))
    assert second.clock.now() == "2026-11-17T11:25:00Z"
    second.ingest(demo_events())
    assert table(second, "SELECT COUNT(*) FROM alerts") == [(2,)]


def test_partition_reload_replaces_rather_than_appends():
    eng = Engine()
    eng.ingest(full_day())
    eng.ingest([partition_event("east", rows("east", [1000, 50]), "2026-11-17T10:57:00Z", "p-east-again", load="b")])
    assert table(eng, "SELECT COUNT(*) FROM sales WHERE region = 'east'") == [(2,)]


def test_a_new_failure_after_recovery_gets_the_next_sequence_number():
    eng = Engine()
    evs = [e for e in full_day() if e.get("region") != "west"]
    evs += [marker_event("2026-11-17T11:15:00Z", "k1"),
            partition_event("west", rows("west", [1234, 1]), "2026-11-17T11:25:00Z", "p-west-b", load="b"),
            # a bad reload later in the morning
            partition_event("west", rows("west", [1234]), "2026-11-17T12:00:00Z", "p-west-c", load="c")]
    eng.ingest(evs)
    assert table(eng, "SELECT incident_id, status FROM incidents ORDER BY seq") == [
        ("DQ-daily_sales-20261116-01", "resolved"), ("DQ-daily_sales-20261116-02", "open")]
    assert table(eng, "SELECT incident_id, kind FROM alerts ORDER BY at") == [
        ("DQ-daily_sales-20261116-01", "opened"), ("DQ-daily_sales-20261116-01", "resolved"),
        ("DQ-daily_sales-20261116-02", "opened")]


def test_alert_outbox_rejects_a_second_identical_alert():
    eng = Engine()
    eng.ingest(full_day()[:3] + [marker_event("2026-11-17T11:15:00Z", "k1")])
    assert eng._alert("DQ-daily_sales-20261116-01", "opened", "2026-11-17T11:30:00Z", "again") is False
    assert table(eng, "SELECT COUNT(*) FROM alerts") == [(1,)]
