# Data quality incident lab

**When a daily load says "success", is the data actually complete?** This repository replays simulated mornings of a data pipeline for a fictional distributor with four sales regions. It checks each load against a source manifest, opens one incident when something is wrong, and closes it only after recovery is verified. It runs offline with Python and SQLite: no cloud services, no Slack or email, no API keys.

The decision it supports is the one an analyst makes at 06:15: can the morning dashboard be trusted, and if not, what exactly is missing?

**Try it in your browser:** [step through the morning and verify recovery](https://hafizzain502.github.io/analytics-playground/monitoring/) (synthetic data, no install).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/incident-timeline-dark.svg">
  <img alt="Step chart of regions loaded between 05:35 and 06:40 local time. Three of four regions are present from 05:58. The incident is open from 06:15 to 06:25. At 06:22 all four regions are present but west is short, so the incident stays open until the full reload at 06:25. There are two alerts, at 06:15 and 06:25, and none at the 06:20 repeat." src="assets/incident-timeline-light.svg" width="720">
</picture>

| Local time (EST) | What arrived | Monitor's verdict | Alerts so far |
|---|---|---|---|
| 05:40–05:58 | Manifest; east, north and south partitions | pending (due 06:00, 15 min grace) | 0 |
| 06:14 | Scheduled check | pending | 0 |
| 06:15 | Success marker, west still missing | opens `DQ-daily_sales-20261116-01`: `partition_missing:west` | 1 |
| 06:20 | Same success marker again | same incident, no new alert | 1 |
| 06:22 | West loads 56 of 80 rows | still open: `row_count_mismatch:west`, `reconciliation_out_of_tolerance:west` | 1 |
| 06:25 | West reloads all 80 rows; new marker | resolved: 4 of 4 partitions, counts and totals match | 2 |

The table is the output of `python -m dqlab demo`; the same numbers are asserted in [`tests/test_demo.py`](tests/test_demo.py).

## Quick start

The monitor uses only the Python standard library (checked on Python 3.9 and 3.14). The test suite uses pytest 9, which needs Python 3.10 or newer.

```bash
python -m dqlab demo          # the morning above, step by step
python -m dqlab list          # all 13 scenarios
python -m dqlab check         # every scenario against its hand-written checkpoints
python -m pip install -r requirements-dev.txt && python -m pytest -q
```

`python -m dqlab run <scenario> --db monitor.sqlite` keeps the SQLite file so you can query `incidents`, `incident_log` and `alerts` yourself.

## What is checked

For each business date (local to America/New_York), after every batch of log lines:

1. **Freshness**: a success marker by 06:00 + 15 minutes. Before that the day is *pending*, not failed.
2. **Manifest available**: without the source's own counts, nothing can be verified.
3. **Presence by partition**: all four regions loaded. A region that loaded zero rows is present.
4. **Expected source counts**: rows per region equal the manifest.
5. **Uniqueness**: `order_id` is unique across the day.
6. **Non-null business fields**: `order_id`, `order_ts_utc`, `amount_cents`. `customer_id` may be empty for guest orders.
7. **Reconciliation**: each region's amount total is within max(100 cents, 0.5%) of the manifest's control total, using integer cents.

The SQL for checks 3–7 is in [`sql/checks/`](sql/checks). The full rule set, written so it can be ported to JavaScript with identical results, is in [`docs/rules.md`](docs/rules.md).

<details>
<summary>Make a prediction: four regions present, east has 1 row where 100 are expected</summary>

A presence-only monitor would call this complete. Here it opens an incident with `row_count_mismatch:east` and `reconciliation_out_of_tolerance:east`, and resolves only when east reloads all 100 rows. Run `python -m dqlab run low_row_count`.

</details>

## Edge cases covered

| Case | Scenario | Result |
|---|---|---|
| Upstream job paused, then retried | `pause_retry` | Pending at 06:14, `freshness_missed` at 06:16, one incident, resolved at 06:30 |
| Legitimate zero-activity day | `zero_activity_day` | Healthy: empty partitions match a manifest of zero rows and zero cents |
| Source manifest unavailable | `manifest_unavailable` | Incident until the manifest arrives; counts and totals are marked *not run*, never passed |
| Late event near midnight | `late_event_timezone` | An order stamped 04:58Z on 17 Nov is filed under 16 Nov, its local date |
| Out-of-order log lines | `out_of_order_batch` | Lines delivered together are applied in emitted order, so no false incident |
| Daylight saving | `dst_spring_forward`, `dst_fall_back` | Deadline is 10:15Z on 8 Mar 2026 and 11:15Z on 1 Nov 2026 |
| Replays and retries | tests | Re-delivering the whole log adds nothing; a fresh run gives the same incident IDs |

Incident IDs have the form `DQ-<dataset>-<YYYYMMDD>-<nn>`. A repeated marker, a scheduled check or a re-delivered line keeps the same ID and sends no new alert. A new failure after recovery gets `-02`. Alerts are rows in a local SQLite outbox with a unique key per incident and kind; nothing leaves the machine.

## Runbook and docs

- [`docs/runbook.md`](docs/runbook.md): what to do for each cause code, and how recovery is verified.
- [`docs/rules.md`](docs/rules.md): portable specification, with a worked table to check a port against.
- [`docs/architecture.md`](docs/architecture.md): flow diagram, tables, sample files and the scenario list.

## Browser fixture

[`data/playground/monitoring.json`](data/playground/monitoring.json) holds every scenario's event timeline and the engine's state after each batch, including pause and retry, removing any one region, and recovery. [`data/playground/manifest.json`](data/playground/manifest.json) records the SHA-256 of every input file and the expected end state of each scenario. Rebuild both with `python -m dqlab export-playground`; a test fails if they are out of date.

## Optional simulated summary

[`examples/simulated_summary.md`](examples/simulated_summary.md) shows an incident write-up produced by `python -m dqlab summary missing_region_west`. It is labelled as simulated: a fixed template fills it from the incident tables, with no AI model or network call. Detection and recovery never use it.

## What I would check before using this at work

- Whether the source manifest is produced independently of the load. A manifest written by the same job can agree with a broken load.
- The real grace period and who is told at 06:15, compared with when the dashboard is actually read.
- Whether "zero rows" is ever legitimate for each region, and who confirms planned closures in advance.
- The tolerance: 0.5% fits these invented amounts, not necessarily real refunds, tax or currency conversion.
- Late-arriving data after a day has been verified: should it reopen the day, or be reported separately?
- How partition reloads interact with late rows already stored (here a reload replaces them).
- Alert routing, on-call ownership and retention of the incident log, none of which are simulated here.

## Limits

All data is synthetic and the business is invented. One dataset, one timezone and a single SQLite file are modelled. Scheduling, alert delivery and access control are out of scope by design.

## Repository layout

```text
dqlab/            monitor package (standard library only)
sql/              schema.sql and the check queries
data/sample/      synthetic sales CSVs, manifests, scenario logs
data/playground/  exported fixture and manifest for the browser companion
docs/             runbook, portable rules, architecture
examples/         labelled simulated summary
scripts/          sample-data generator, chart script
tests/            pytest suite
```

Regenerate inputs and the chart with `python scripts/generate_sample_data.py` and `python scripts/make_chart.py` (the chart needs matplotlib from `requirements-dev.txt`).

## Author

Built by Hafiz Zain Waheed, analytics manager and visiting lecturer in machine learning and business analytics. [Portfolio](https://zainwaheed.com/) · [LinkedIn](https://www.linkedin.com/in/zn-waheed/)
