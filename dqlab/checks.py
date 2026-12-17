"""The six data-quality checks, evaluated for one business date at one instant.

Each check returns a status of ``pass``, ``fail``, ``pending`` or ``not_run``.
``decide`` turns the check results into a day status and an ordered list of
cause codes. The same rules are written out in docs/rules.md for porting.
"""
from __future__ import annotations

import sqlite3

from .config import DatasetConfig
from .store import read_sql
from .timeutil import deadline_utc, due_utc

# Fixed order in which cause codes are reported. Codes are stable strings.
CHECK_ORDER = (
    "freshness",
    "manifest",
    "partition_presence",
    "source_counts",
    "uniqueness",
    "non_null",
    "reconciliation",
)


def _rows(conn: sqlite3.Connection, sql_file: str, **params) -> list[sqlite3.Row]:
    return conn.execute(read_sql(sql_file), params).fetchall()


def run_checks(conn: sqlite3.Connection, cfg: DatasetConfig, business_date: str, now: str) -> dict:
    """Run every check and return a JSON-friendly dict keyed by check name."""
    due = due_utc(cfg, business_date)
    deadline = deadline_utc(cfg, business_date)
    first_marker = conn.execute(
        "SELECT MIN(received_at) FROM success_markers WHERE business_date = ?",
        (business_date,),
    ).fetchone()[0]

    results: dict[str, dict] = {}

    # 1. Freshness: has the upstream job said it finished, and by when?
    if first_marker is None:
        status = "pending" if now < deadline else "fail"
        results["freshness"] = {
            "status": status,
            "due_utc": due,
            "deadline_utc": deadline,
            "first_marker_utc": None,
        }
    else:
        results["freshness"] = {
            "status": "pass",
            "due_utc": due,
            "deadline_utc": deadline,
            "first_marker_utc": first_marker,
            "on_time": first_marker <= deadline,
        }

    # 2. Manifest availability: one manifest row per required region.
    manifest_regions = {
        r[0]
        for r in conn.execute(
            "SELECT region FROM manifests WHERE business_date = ?", (business_date,)
        )
    }
    missing_manifest = sorted(set(cfg.required_regions) - manifest_regions)
    results["manifest"] = {
        "status": "fail" if missing_manifest else "pass",
        "missing_regions": missing_manifest,
    }
    manifest_ok = not missing_manifest

    # 3. Presence by partition (zero-row partitions count as present).
    missing = [r["region"] for r in _rows(conn, "checks/partition_presence.sql", business_date=business_date)]
    results["partition_presence"] = {
        "status": "fail" if missing else "pass",
        "missing_regions": missing,
    }

    # 4. Expected source counts (needs the manifest).
    if manifest_ok:
        mismatches = [
            {"region": r["region"], "expected_rows": r["expected_rows"], "actual_rows": r["actual_rows"]}
            for r in _rows(conn, "checks/source_counts.sql", business_date=business_date)
            if r["expected_rows"] != r["actual_rows"]
        ]
        results["source_counts"] = {"status": "fail" if mismatches else "pass", "mismatches": mismatches}
    else:
        results["source_counts"] = {"status": "not_run", "reason": "manifest_unavailable"}

    # 5. Uniqueness of order_id across the whole business date.
    dupes = [
        {"order_id": r["order_id"], "copies": r["copies"]}
        for r in _rows(conn, "checks/uniqueness.sql", business_date=business_date)
    ]
    results["uniqueness"] = {"status": "fail" if dupes else "pass", "duplicates": dupes}

    # 6. Non-null business fields.
    null_row = _rows(conn, "checks/non_null.sql", business_date=business_date)[0]
    nulls = {f: int(null_row[f]) for f in cfg.non_null_fields if int(null_row[f]) > 0}
    results["non_null"] = {"status": "fail" if nulls else "pass", "null_counts": nulls}

    # 7. Reconciliation of control totals within tolerance (needs the manifest).
    if manifest_ok:
        out = [
            {
                "region": r["region"],
                "expected_cents": r["expected_cents"],
                "actual_cents": r["actual_cents"],
                "diff_cents": r["diff_cents"],
            }
            for r in _rows(
                conn,
                "checks/reconciliation.sql",
                business_date=business_date,
                abs_cents=cfg.tolerance_abs_cents,
                bps=cfg.tolerance_bps,
            )
            if not r["within_tolerance"]
        ]
        results["reconciliation"] = {"status": "fail" if out else "pass", "out_of_tolerance": out}
    else:
        results["reconciliation"] = {"status": "not_run", "reason": "manifest_unavailable"}

    return results


def decide(checks: dict) -> tuple[str, list[str]]:
    """Return (day_status, causes).

    * No success marker yet and the deadline has not passed -> ``pending``.
    * No success marker after the deadline -> incident with ``freshness_missed``
      only: the upstream job has not claimed completion, so partial data is
      expected and not judged yet.
    * Marker received -> every data check is judged; any failure is a cause.
    """
    fresh = checks["freshness"]["status"]
    if fresh == "pending":
        return "pending", []
    if fresh == "fail":
        return "incident_open", ["freshness_missed"]

    causes: list[str] = []
    if checks["manifest"]["status"] == "fail":
        causes.append("manifest_unavailable")
    causes += [f"partition_missing:{r}" for r in checks["partition_presence"]["missing_regions"]]
    if checks["source_counts"]["status"] == "fail":
        causes += [f"row_count_mismatch:{m['region']}" for m in checks["source_counts"]["mismatches"]]
    if checks["uniqueness"]["status"] == "fail":
        causes.append("duplicate_order_id")
    causes += [f"null_business_field:{f}" for f in sorted(checks["non_null"]["null_counts"])]
    if checks["reconciliation"]["status"] == "fail":
        causes += [f"reconciliation_out_of_tolerance:{m['region']}" for m in checks["reconciliation"]["out_of_tolerance"]]
    return ("incident_open" if causes else "healthy"), causes
