"""Tiny hand-made inputs, independent of the generated sample data."""
DATE = "2026-11-16"
REGIONS = ("east", "north", "south", "west")


def rows(region, amounts, start=1):
    return [
        {"order_id": f"{region[0].upper()}-{start + i}", "order_ts_utc": "2026-11-16T15:00:00Z",
         "amount_cents": a, "customer_id": f"C{start + i}"}
        for i, a in enumerate(amounts)
    ]


def manifest_event(expected, received="2026-11-17T10:40:00Z", eid="m1"):
    """expected: {region: (rows, cents)}"""
    return {"event_id": eid, "type": "manifest_published", "business_date": DATE, "received_at": received,
            "regions": {r: {"expected_rows": n, "control_total_cents": c} for r, (n, c) in expected.items()}}


def partition_event(region, row_list, received, eid, load="a"):
    return {"event_id": eid, "type": "partition_loaded", "business_date": DATE, "region": region,
            "load_id": f"{region}:{load}", "received_at": received, "rows": row_list}


def marker_event(received, eid, run_id="r1"):
    return {"event_id": eid, "type": "success_marker", "business_date": DATE, "received_at": received,
            "run_id": run_id}


def tick_event(received, eid):
    return {"event_id": eid, "type": "tick", "business_date": DATE, "received_at": received}


def full_day(amounts=None):
    """Manifest plus four partitions of two rows each, loaded before 06:00 EST (11:00Z)."""
    amounts = amounts or {"east": [1000, 50], "north": [2000, 300], "south": [700, 700], "west": [1234, 1]}
    evs = [manifest_event({r: (len(a), sum(a)) for r, a in amounts.items()})]
    for i, r in enumerate(REGIONS):
        evs.append(partition_event(r, rows(r, amounts[r]), f"2026-11-17T10:5{i}:00Z", f"p-{r}"))
    return evs
