# Runbook: `daily_sales` load incidents

For the on-call analyst when an incident `DQ-daily_sales-<YYYYMMDD>-<nn>` is opened. Everything here refers to the simulated setup in this repository; adapt the commands before using the ideas elsewhere.

## 1. Read the incident

```bash
python -m dqlab run <scenario-id> --db monitor.sqlite
sqlite3 monitor.sqlite "SELECT incident_id, status, opened_at, causes FROM incidents;"
sqlite3 monitor.sqlite "SELECT at, action, detail FROM incident_log ORDER BY rowid;"
```

Times in the database are UTC. The deadline is 06:15 local (America/New_York): 11:15Z in winter, 10:15Z in summer.

## 2. Find the cause and act

| Cause code | What it means | First action | Do not |
|---|---|---|---|
| `freshness_missed` | No success marker by 06:15 local | Check whether the upstream job is running, paused or failed. Ask for a rerun if it failed | Do not mark the day complete because most partitions are already there |
| `partition_missing:<region>` | The job reported success but a required region never loaded | Ask the source owner to reload that region | Do not treat a missing region as zero sales |
| `row_count_mismatch:<region>` | The region loaded, but its row count differs from the manifest | Compare the load with the manifest; a partial extract usually needs a full reload of that region | Do not close the incident because the partition now exists |
| `reconciliation_out_of_tolerance:<region>` | The region's amount total differs from the manifest's control total by more than max(100 cents, 0.5%) | If counts match, look for changed amounts, currency or rounding at the source | Do not widen the tolerance to make the alert go away |
| `duplicate_order_id` | The same order appears more than once in the day | Find the overlapping loads (`load_id`) and ask for a deduplicated reload | Do not delete rows by hand in the monitored store |
| `null_business_field:<field>` | A required field is empty | Identify the rows and the source change that caused it | Do not fill in default values |
| `manifest_unavailable` | No source manifest, so counts and totals cannot be verified | Ask for the manifest to be republished | Do not declare the day healthy on presence alone |

## 3. Retries and repeated signals

- A repeated success marker, a scheduled check or a re-delivered log line never opens a second incident and never sends a second alert. The incident ID stays the same until it resolves.
- If the cause changes while open (for example from `partition_missing:west` to `row_count_mismatch:west` after a partial reload), the change is written to `incident_log` without a new alert.

## 4. Verify recovery

The incident resolves on its own at the first check where every condition holds:

1. a success marker exists for the date;
2. a manifest exists for all four regions;
3. all four partitions are present;
4. each region's row count equals the manifest;
5. order IDs are unique and required fields are filled;
6. each region's total is within tolerance.

A `resolved` alert is written once. If the same date fails again later, a new incident with the next sequence number (`-02`) is opened.

## 5. Late rows and timezones

Rows that arrive after their partition loaded are filed under the local business date of their own timestamp. An order at 23:58 EST on 16 Nov is stamped 04:58Z on 17 Nov and still belongs to 16 Nov. A full partition reload replaces any late rows already filed for that region and date, so the reload must contain them.

## 6. Legitimate zero days

A region with zero rows is healthy only when the manifest also says zero rows and zero cents (for example, a planned closure). An empty partition against a non-zero manifest is a `row_count_mismatch`.

## 7. Closing notes

Record in the incident notes what the source owner changed and whether the manifest or the tolerance needs review. The optional simulated summary (`python -m dqlab summary <scenario-id>`) can draft the timeline from the incident tables. It is labelled simulated and is not used to detect or resolve anything.
