"""Each check on small hand-made partitions."""
from dqlab.engine import Engine

from helpers import DATE, REGIONS, full_day, manifest_event, marker_event, partition_event, rows

MARK = marker_event("2026-11-17T11:05:00Z", "k1")


def run(events):
    eng = Engine()
    eng.ingest(events)
    return eng.snapshot(DATE)


def replace_partition(events, region, new_rows):
    out = [e for e in events if e.get("region") != region]
    out.append(partition_event(region, new_rows, "2026-11-17T10:58:00Z", f"p-{region}-x"))
    return out


def test_clean_day_is_healthy():
    snap = run(full_day() + [MARK])
    assert snap["status"] == "healthy"
    assert {k: v["status"] for k, v in snap["checks"].items()} == {
        "freshness": "pass", "manifest": "pass", "partition_presence": "pass", "source_counts": "pass",
        "uniqueness": "pass", "non_null": "pass", "reconciliation": "pass"}


def test_duplicate_order_id_across_regions():
    dup = rows("west", [1234, 1])
    dup[1]["order_id"] = "E-1"  # same as the first east order
    snap = run(replace_partition(full_day(), "west", dup) + [MARK])
    assert snap["causes"] == ["duplicate_order_id"]
    assert snap["checks"]["uniqueness"]["duplicates"] == [{"order_id": "E-1", "copies": 2}]


def test_null_amount_is_caught_even_when_the_total_stays_within_tolerance():
    east = rows("east", [1000, 50])
    east[1]["amount_cents"] = None  # total drops by 50 cents, inside the 100-cent tolerance
    snap = run(replace_partition(full_day(), "east", east) + [MARK])
    assert snap["causes"] == ["null_business_field:amount_cents"]
    assert snap["checks"]["reconciliation"]["status"] == "pass"


def test_null_order_id_and_timestamp():
    north = rows("north", [2000, 300])
    north[0]["order_id"] = None
    north[1]["order_ts_utc"] = None
    snap = run(replace_partition(full_day(), "north", north) + [MARK])
    assert snap["causes"] == ["null_business_field:order_id", "null_business_field:order_ts_utc"]


def test_null_customer_id_is_allowed():
    south = rows("south", [700, 700])
    south[0]["customer_id"] = None  # guest order
    assert run(replace_partition(full_day(), "south", south) + [MARK])["status"] == "healthy"


def _tolerance_case(expected_cents, actual_cents):
    evs = [manifest_event({r: (1, expected_cents) for r in REGIONS})]
    for i, r in enumerate(REGIONS):
        amount = actual_cents if r == "east" else expected_cents
        evs.append(partition_event(r, rows(r, [amount]), f"2026-11-17T10:5{i}:00Z", f"p-{r}"))
    return run(evs + [MARK])["status"]


def test_reconciliation_tolerance_boundaries():
    # Large total: 0.5% of 100,000 cents = 500 cents.
    assert _tolerance_case(100_000, 100_500) == "healthy"
    assert _tolerance_case(100_000, 100_501) == "incident_open"
    assert _tolerance_case(100_000, 99_500) == "healthy"
    assert _tolerance_case(100_000, 99_499) == "incident_open"
    # Small total: the 100-cent absolute floor applies.
    assert _tolerance_case(1_000, 1_100) == "healthy"
    assert _tolerance_case(1_000, 1_101) == "incident_open"


def test_empty_partition_is_present_but_fails_counts_when_rows_were_expected():
    snap = run(replace_partition(full_day(), "south", []) + [MARK])
    assert snap["regions"]["south"]["present"] is True
    assert snap["causes"] == ["row_count_mismatch:south", "reconciliation_out_of_tolerance:south"]


def test_marker_before_deadline_with_bad_data_opens_immediately():
    evs = [e for e in full_day() if e.get("region") != "east"] + [marker_event("2026-11-17T10:59:00Z", "early")]
    snap = run(evs)
    assert snap["status"] == "incident_open"  # 05:59 EST, before the deadline
    assert snap["causes"] == ["partition_missing:east"]


def test_missing_marker_reports_freshness_only():
    eng = Engine()
    eng.ingest(full_day()[:2] + [{"event_id": "t", "type": "tick", "business_date": DATE,
                                    "received_at": "2026-11-17T11:15:00Z"}])
    snap = eng.snapshot(DATE)
    assert snap["causes"] == ["freshness_missed"]  # deadline is inclusive: 11:15:00 is late without a marker
