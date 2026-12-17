# Monitoring rules (portable specification)

This page states every rule the Python engine applies, in enough detail to re-implement it in another language (the browser companion uses JavaScript) and get the same states as [`data/playground/monitoring.json`](../data/playground/monitoring.json). If this page and the code disagree, that is a bug; the tests in [`tests/`](../tests) and the hand-written checkpoints in each scenario file are the arbiter.

Python sources: [`dqlab/engine.py`](../dqlab/engine.py), [`dqlab/checks.py`](../dqlab/checks.py), [`dqlab/timeutil.py`](../dqlab/timeutil.py), SQL in [`sql/checks/`](../sql/checks).

## 1. Configuration

| Name | Value | Meaning |
|---|---|---|
| `dataset` | `daily_sales` | Used in incident IDs |
| `timezone` | `America/New_York` | Business dates and the due time are local to this zone |
| `required_regions` | `east`, `north`, `south`, `west` | Always processed in this (alphabetical) order |
| `due_local` | `06:00` | The load for business date D is due at 06:00 local on D + 1 |
| `grace_minutes` | `15` | Elapsed minutes added to the due instant |
| `tolerance_abs_cents` | `100` | Absolute floor of the reconciliation tolerance |
| `tolerance_bps` | `50` | Relative tolerance, in basis points (50 = 0.5%) |
| `non_null_fields` | `order_id`, `order_ts_utc`, `amount_cents` | `customer_id` may be null (guest orders) |

## 2. Time

- Every instant is a UTC string `YYYY-MM-DDTHH:MM:SSZ`. Inputs with an explicit offset are converted; inputs without an offset are rejected. In this format, string comparison is the same as time comparison.
- **Business date of a row** = the calendar date of `order_ts_utc` converted to `America/New_York`. Example: `2026-11-17T04:58:30Z` is 23:58:30 EST on 16 Nov, so it belongs to `2026-11-16`.
- **Due instant** for D = local 06:00 on D + 1, converted to UTC. **Deadline** = due + 15 minutes of elapsed time.
- **Wall times that do not exist** (spring-forward gap, 02:00–02:59 on the second Sunday of March) move forward by the gap: 02:30 becomes 03:30 EDT. **Wall times that occur twice** (01:00–01:59 on the first Sunday of November) use the first occurrence (EDT). 06:00 is never affected, but the UTC offset on the run morning is:

| Business date | Run morning | Due (UTC) | Deadline (UTC) |
|---|---|---|---|
| 2026-03-06 | Sat 7 Mar, EST | 2026-03-07T11:00:00Z | 2026-03-07T11:15:00Z |
| 2026-03-07 | Sun 8 Mar, EDT | 2026-03-08T10:00:00Z | 2026-03-08T10:15:00Z |
| 2026-10-30 | Sat 31 Oct, EDT | 2026-10-31T10:00:00Z | 2026-10-31T10:15:00Z |
| 2026-10-31 | Sun 1 Nov, EST | 2026-11-01T11:00:00Z | 2026-11-01T11:15:00Z |
| 2026-11-16 | Tue 17 Nov, EST | 2026-11-17T11:00:00Z | 2026-11-17T11:15:00Z |

The fixture stores `due_utc` and `deadline_utc` for every scenario, so a browser port does not need a timezone library to reproduce the states.

## 3. Events

Each log line has `event_id`, `type`, `received_at` (when the monitor got it) and `emitted_at` (when the source wrote it; defaults to `received_at`).

| Type | Payload | Effect |
|---|---|---|
| `manifest_published` | `business_date`, `regions{r: {expected_rows, control_total_cents}}` | Replaces the manifest for D |
| `partition_loaded` | `business_date`, `region`, `load_id`, `rows[]` | Deletes every stored row for (D, region), then stores these rows. The partition now exists, even with zero rows |
| `late_rows` | `load_id`, `rows[]` (each with `region`, `order_ts_utc`) | Each row is added to the business date of its own timestamp (section 2). A row without `order_ts_utc` is an error. Late rows do not create a partition |
| `success_marker` | `business_date`, `run_id` | Upstream says the job finished. Repeats are stored |
| `tick` | `business_date` | Scheduled status check; changes no data |

Any event except `late_rows` adds its business date to the set of **tracked dates**; `late_rows` adds the dates its rows map to.

## 4. Ordering, batching and idempotency

1. Drop any event whose `event_id` was already accepted (in an earlier call or earlier in the same list).
2. Sort the remaining events by `(received_at, emitted_at, event_id)`.
3. Group them into **batches** of equal `received_at`. For each batch in order: set the clock to `received_at` (it may never move backwards; an older `received_at` in a later call is an error), apply the events in sorted order, then **evaluate every tracked date once**.

So lines delivered together are applied in the order the source emitted them, whatever order they appear in the file. Lines delivered at different times are applied in delivery order; a check that runs between them sees only what had arrived.

## 5. Checks for business date D at instant `now`

| # | Check | Rule | Status values |
|---|---|---|---|
| 1 | freshness | `first_marker` = earliest `received_at` of a success marker for D. No marker and `now < deadline` → `pending`. No marker and `now >= deadline` → `fail`. Marker present → `pass` | pending / fail / pass |
| 2 | manifest | Fails if any required region has no manifest row for D | fail / pass |
| 3 | partition_presence | Required regions with no partition for D, alphabetical | fail / pass |
| 4 | source_counts | For each **present** region: stored row count must equal `expected_rows`. Not run if check 2 failed | fail / pass / not_run |
| 5 | uniqueness | Non-null `order_id` values occurring more than once across all regions of D | fail / pass |
| 6 | non_null | Count nulls in each non-null field across D | fail / pass |
| 7 | reconciliation | For each **present** region: `actual` = sum of non-null `amount_cents`; passes when `abs(actual − expected) × 10000 ≤ max(100 × 10000, abs(expected) × 50)`. Not run if check 2 failed | fail / pass / not_run |

All arithmetic is on integers. A zero-row partition with `expected_rows = 0` and `control_total_cents = 0` passes checks 4 and 7 (a legitimate zero-activity day).

## 6. Decision

```
if freshness == pending:  status = pending,        causes = []
elif freshness == fail:   status = incident_open,  causes = ["freshness_missed"]
else:
    causes = []
    if manifest failed:            causes += ["manifest_unavailable"]
    for r in missing regions:      causes += ["partition_missing:" + r]
    for r in count mismatches:     causes += ["row_count_mismatch:" + r]
    if duplicates:                 causes += ["duplicate_order_id"]
    for f in sorted null fields:   causes += ["null_business_field:" + f]
    for r in out-of-tolerance:     causes += ["reconciliation_out_of_tolerance:" + r]
    status = incident_open if causes else healthy
```

Without a success marker, only `freshness_missed` is reported: the upstream job has not claimed to be finished, so partial data is expected and not judged. Once a marker exists, the data checks decide, and a late marker no longer counts as a failure.

## 7. Incidents and alerts

- **Incident ID**: `DQ-<dataset>-<YYYYMMDD of D>-<seq>` with `seq` two digits, starting at `01`.
- `incident_open` and no open incident for D → create one with `seq` = (incidents already created for D) + 1, and write one `opened` alert.
- `incident_open` and an incident is already open → keep the same ID. If the cause list changed, record `causes_changed`; otherwise `still_open`. **No alert either way.**
- `healthy` and an incident is open → mark it resolved at `now` and write one `resolved` alert.
- `pending`, or `healthy` with nothing open → no change.
- Alerts are rows in a local SQLite outbox with a unique key `(incident_id, kind)`, so at most two alerts exist per incident. Nothing is sent over a network.

## 8. Worked check against the fixture

Headline scenario `missing_region_west` (business date 2026-11-16):

| Local time | Batch | Status | Open incident | Alerts |
|---|---|---|---|---|
| 06:14 EST | tick | pending | none | 0 |
| 06:15 EST | success marker r1 (east, north, south present) | incident_open: `partition_missing:west` | DQ-daily_sales-20261116-01 | 1 |
| 06:20 EST | repeat marker r1 | incident_open (still_open) | same | 1 |
| 06:22 EST | west loads 56 of 80 rows | incident_open: `row_count_mismatch:west`, `reconciliation_out_of_tolerance:west` | same | 1 |
| 06:25 EST | west reloads 80 rows; marker r2 | healthy (resolved) | none | 2 |

A port is correct when, for every scenario in the fixture, it reproduces each step's `status`, `causes`, `open_incident_id`, `incidents_opened` and `alerts_sent`.
