# Simulated incident summary: `missing_region_west`

> **Simulated summary.** Written offline by a fixed template in `dqlab/summary.py` from the incident records below. No AI model or network call produced it, and incident detection does not depend on it.

## DQ-daily_sales-20261116-01

- daily_sales for business date 2026-11-16 was flagged at 06:15 EST (`incidents.opened_at` = 2026-11-17T11:15:00Z).
- Opening cause: partition_missing:west (`incident_log` row 1).
- At 06:22 EST the causes changed to row_count_mismatch:west, reconciliation_out_of_tolerance:west (`incident_log.action` = causes_changed).
- Recovery was verified at 06:25 EST: every check passed (`incidents.resolved_at` = 2026-11-17T11:25:00Z).
- Alerts written to the local outbox: 2 (opened at 06:15 EST, resolved at 06:25 EST). Repeated success markers and status checks did not add alerts.

## Source rows

```text
DQ-daily_sales-20261116-01  2026-11-17T11:15:00Z  opened          ["partition_missing:west"]
DQ-daily_sales-20261116-01  2026-11-17T11:22:00Z  causes_changed  ["row_count_mismatch:west", "reconciliation_out_of_tolerance:west"]
DQ-daily_sales-20261116-01  2026-11-17T11:25:00Z  resolved        all checks passed
```
