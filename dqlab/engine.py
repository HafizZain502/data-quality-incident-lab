"""Event ingestion, evaluation and the incident lifecycle.

Processing rules (see docs/rules.md for the portable version):

1. Events already stored (same ``event_id``) are ignored. Re-delivering a log
   is therefore a no-op.
2. New events are sorted by ``(received_at, emitted_at, event_id)`` and grouped
   into batches by ``received_at``. Within a batch, the emitter's own order wins,
   so a shuffled log delivered at once gives the same result.
3. After each batch the simulated clock moves to the batch's ``received_at`` and
   every tracked business date is evaluated once.
4. A failing date with no open incident opens one (and one ``opened`` alert). A
   failing date with an open incident only updates the causes; no alert. A
   healthy date with an open incident resolves it (one ``resolved`` alert).
"""
from __future__ import annotations

import copy
import json
import sqlite3
from dataclasses import dataclass, field
from itertools import groupby

from .checks import decide, run_checks
from .clock import SimulatedClock
from .config import DEFAULT_CONFIG, DatasetConfig
from .store import connect
from .timeutil import business_date_of, local_label, normalise_utc

EVENT_TYPES = {"manifest_published", "partition_loaded", "late_rows", "success_marker", "tick"}


def incident_id_for(cfg: DatasetConfig, business_date: str, seq: int) -> str:
    """Deterministic, human-readable incident ID. Stable across retries and replays."""
    return f"DQ-{cfg.name}-{business_date.replace('-', '')}-{seq:02d}"


@dataclass
class BatchResult:
    received_at: str
    events: list[dict]
    skipped_event_ids: list[str] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)
    snapshots: dict[str, dict] = field(default_factory=dict)


class Engine:
    def __init__(self, cfg: DatasetConfig = DEFAULT_CONFIG, db_path: str = ":memory:"):
        self.cfg = cfg
        self.conn: sqlite3.Connection = connect(cfg, db_path)
        last = self.conn.execute("SELECT MAX(received_at) FROM events").fetchone()[0]
        self.clock = SimulatedClock(last)

    # ------------------------------------------------------------------ ingest
    def ingest(self, events: list[dict]) -> list[BatchResult]:
        """Apply a list of log events. Returns one result per processed batch."""
        fresh: list[dict] = []
        seen_now: set[str] = set()
        skipped: list[str] = []
        for raw in events:
            ev = _normalise_event(raw)
            known = self.conn.execute("SELECT 1 FROM events WHERE event_id = ?", (ev["event_id"],)).fetchone()
            if known or ev["event_id"] in seen_now:
                skipped.append(ev["event_id"])
                continue
            seen_now.add(ev["event_id"])
            fresh.append(ev)

        fresh.sort(key=lambda e: (e["received_at"], e["emitted_at"], e["event_id"]))
        results: list[BatchResult] = []
        for received_at, group in groupby(fresh, key=lambda e: e["received_at"]):
            batch = list(group)
            self.clock.advance_to(received_at)
            result = BatchResult(received_at=received_at, events=batch)
            with self.conn:
                for ev in batch:
                    self._apply(ev)
                result.actions, result.snapshots = self._evaluate_all()
            results.append(result)
        if results:
            results[0].skipped_event_ids = skipped
        elif skipped:
            results.append(BatchResult(received_at=self.clock.peek() or "", events=[], skipped_event_ids=skipped))
        return results

    def _apply(self, ev: dict) -> None:
        seq = self.conn.execute("SELECT COALESCE(MAX(applied_seq), 0) + 1 FROM events").fetchone()[0]
        self.conn.execute(
            "INSERT INTO events(event_id, received_at, emitted_at, type, business_date, payload, applied_seq)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ev["event_id"], ev["received_at"], ev["emitted_at"], ev["type"], ev.get("business_date"),
             json.dumps(ev, sort_keys=True), seq),
        )
        kind = ev["type"]
        if kind == "late_rows":
            self._apply_late_rows(ev)
            return
        date = ev["business_date"]
        self._track(date)
        if kind == "manifest_published":
            self.conn.execute("DELETE FROM manifests WHERE business_date = ?", (date,))
            for region, m in sorted(ev["regions"].items()):
                self.conn.execute(
                    "INSERT INTO manifests(business_date, region, expected_rows, control_total_cents, received_at)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (date, region, int(m["expected_rows"]), int(m["control_total_cents"]), ev["received_at"]),
                )
        elif kind == "partition_loaded":
            region = ev["region"]
            # Partition overwrite: a reload replaces every row for (date, region),
            # including rows that arrived earlier as late rows.
            self.conn.execute("DELETE FROM sales WHERE business_date = ? AND region = ?", (date, region))
            self.conn.execute(
                "INSERT OR REPLACE INTO partitions(business_date, region, load_id, loaded_at) VALUES (?, ?, ?, ?)",
                (date, region, ev["load_id"], ev["received_at"]),
            )
            self._insert_rows(date, region, ev["load_id"], ev["rows"])
        elif kind == "success_marker":
            self.conn.execute(
                "INSERT INTO success_markers(event_id, business_date, run_id, received_at) VALUES (?, ?, ?, ?)",
                (ev["event_id"], date, ev.get("run_id", ""), ev["received_at"]),
            )
        # "tick" only advances the clock and tracks the date.

    def _apply_late_rows(self, ev: dict) -> None:
        """Rows that arrive after their partition loaded. Each row is assigned to
        the business date of its own timestamp in the business timezone, not to
        the date it arrived on and not to its UTC date."""
        by_date: dict[tuple[str, str], list[dict]] = {}
        for row in ev["rows"]:
            if not row.get("order_ts_utc"):
                raise ValueError(f"late row without order_ts_utc cannot be assigned a date: {row}")
            date = business_date_of(self.cfg, row["order_ts_utc"])
            by_date.setdefault((date, row["region"]), []).append(row)
        for (date, region), rows in sorted(by_date.items()):
            self._track(date)
            self._insert_rows(date, region, f"{ev['load_id']}:{date}:{region}", rows)

    def _insert_rows(self, date: str, region: str, load_id: str, rows: list[dict]) -> None:
        self.conn.executemany(
            "INSERT OR REPLACE INTO sales(business_date, region, load_id, line_no, order_id, order_ts_utc,"
            " amount_cents, customer_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (date, region, load_id, i, r.get("order_id"), r.get("order_ts_utc"),
                 None if r.get("amount_cents") is None else int(r["amount_cents"]), r.get("customer_id"))
                for i, r in enumerate(rows, start=1)
            ],
        )

    def _track(self, date: str) -> None:
        self.conn.execute("INSERT OR IGNORE INTO tracked_dates(business_date) VALUES (?)", (date,))

    # ---------------------------------------------------------------- evaluate
    def _evaluate_all(self) -> tuple[list[dict], dict[str, dict]]:
        actions: list[dict] = []
        snapshots: dict[str, dict] = {}
        now = self.clock.now()
        dates = [r[0] for r in self.conn.execute("SELECT business_date FROM tracked_dates ORDER BY business_date")]
        for date in dates:
            checks = run_checks(self.conn, self.cfg, date, now)
            status, causes = decide(checks)
            actions += self._apply_decision(date, status, causes, now)
            snapshots[date] = self.snapshot(date, checks=checks)
        return actions, snapshots

    def _apply_decision(self, date: str, status: str, causes: list[str], now: str) -> list[dict]:
        open_row = self.conn.execute(
            "SELECT incident_id, causes FROM incidents WHERE dataset = ? AND business_date = ? AND status = 'open'",
            (self.cfg.name, date),
        ).fetchone()
        label = local_label(self.cfg, now)
        if status == "incident_open":
            causes_json = json.dumps(causes)
            if open_row is None:
                seq = self.conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) + 1 FROM incidents WHERE dataset = ? AND business_date = ?",
                    (self.cfg.name, date),
                ).fetchone()[0]
                inc = incident_id_for(self.cfg, date, seq)
                self.conn.execute(
                    "INSERT INTO incidents(incident_id, dataset, business_date, seq, status, opened_at, causes)"
                    " VALUES (?, ?, ?, ?, 'open', ?, ?)",
                    (inc, self.cfg.name, date, seq, now, causes_json),
                )
                self._log(inc, now, "opened", causes_json)
                msg = f"[{label}] {inc} opened for {self.cfg.name} {date}: {', '.join(causes)}"
                sent = self._alert(inc, "opened", now, msg)
                return [{"business_date": date, "action": "opened", "incident_id": inc, "causes": causes, "alert_sent": sent}]
            inc = open_row["incident_id"]
            if open_row["causes"] != causes_json:
                self.conn.execute("UPDATE incidents SET causes = ? WHERE incident_id = ?", (causes_json, inc))
                self._log(inc, now, "causes_changed", causes_json)
                return [{"business_date": date, "action": "causes_changed", "incident_id": inc, "causes": causes, "alert_sent": False}]
            return [{"business_date": date, "action": "still_open", "incident_id": inc, "causes": causes, "alert_sent": False}]
        if status == "healthy" and open_row is not None:
            inc = open_row["incident_id"]
            self.conn.execute(
                "UPDATE incidents SET status = 'resolved', resolved_at = ? WHERE incident_id = ?", (now, inc)
            )
            self._log(inc, now, "resolved", "all checks passed")
            msg = f"[{label}] {inc} resolved for {self.cfg.name} {date}: all checks passed"
            sent = self._alert(inc, "resolved", now, msg)
            return [{"business_date": date, "action": "resolved", "incident_id": inc, "causes": [], "alert_sent": sent}]
        return [{"business_date": date, "action": status, "incident_id": None, "causes": [], "alert_sent": False}]

    def _log(self, inc: str, at: str, action: str, detail: str) -> None:
        self.conn.execute(
            "INSERT INTO incident_log(incident_id, at, action, detail) VALUES (?, ?, ?, ?)", (inc, at, action, detail)
        )

    def _alert(self, inc: str, kind: str, at: str, message: str) -> bool:
        """Write to the local outbox. The UNIQUE key makes a second write a no-op."""
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO alerts(incident_id, kind, at, message) VALUES (?, ?, ?, ?)", (inc, kind, at, message)
        )
        return cur.rowcount == 1

    # ---------------------------------------------------------------- read API
    def snapshot(self, date: str, checks: dict | None = None) -> dict:
        now = self.clock.now()
        if checks is None:
            checks = run_checks(self.conn, self.cfg, date, now)
        status, causes = decide(checks)
        incidents = [
            {
                "incident_id": r["incident_id"],
                "status": r["status"],
                "opened_at": r["opened_at"],
                "resolved_at": r["resolved_at"],
                "causes": json.loads(r["causes"]),
            }
            for r in self.conn.execute(
                "SELECT * FROM incidents WHERE dataset = ? AND business_date = ? ORDER BY seq", (self.cfg.name, date)
            )
        ]
        alerts = [
            dict(r)
            for r in self.conn.execute(
                "SELECT a.incident_id, a.kind, a.at, a.message FROM alerts a"
                " JOIN incidents i ON i.incident_id = a.incident_id"
                " WHERE i.business_date = ? ORDER BY a.at, a.kind", (date,)
            )
        ]
        regions = {}
        for region in self.cfg.required_regions:
            part = self.conn.execute(
                "SELECT 1 FROM partitions WHERE business_date = ? AND region = ?", (date, region)
            ).fetchone()
            agg = self.conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(amount_cents), 0) FROM sales WHERE business_date = ? AND region = ?",
                (date, region),
            ).fetchone()
            man = self.conn.execute(
                "SELECT expected_rows, control_total_cents FROM manifests WHERE business_date = ? AND region = ?",
                (date, region),
            ).fetchone()
            regions[region] = {
                "present": part is not None,
                "rows": agg[0],
                "total_cents": agg[1],
                "expected_rows": man[0] if man else None,
                "expected_total_cents": man[1] if man else None,
            }
        open_ids = [i["incident_id"] for i in incidents if i["status"] == "open"]
        return {
            "business_date": date,
            "now_utc": now,
            "status": status,
            "causes": causes,
            "open_incident_id": open_ids[0] if open_ids else None,
            "incidents_opened": len(incidents),
            "alerts_sent": len(alerts),
            "incidents": incidents,
            "alerts": alerts,
            "regions": regions,
            "checks": checks,
        }


def _normalise_event(raw: dict) -> dict:
    ev = copy.deepcopy(raw)
    if ev.get("type") not in EVENT_TYPES:
        raise ValueError(f"unknown event type: {ev.get('type')!r}")
    if not ev.get("event_id"):
        raise ValueError("event without event_id")
    ev["received_at"] = normalise_utc(ev["received_at"])
    ev["emitted_at"] = normalise_utc(ev.get("emitted_at") or ev["received_at"])
    if ev["type"] != "late_rows" and not ev.get("business_date"):
        raise ValueError(f"{ev['type']} event needs business_date")
    for row in ev.get("rows") or []:
        if row.get("order_ts_utc"):
            row["order_ts_utc"] = normalise_utc(row["order_ts_utc"])
    return ev
