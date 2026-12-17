"""Run a scenario through the engine and describe each step in plain words."""
from __future__ import annotations

from .config import DEFAULT_CONFIG, DatasetConfig
from .engine import Engine
from .timeutil import business_date_of, deadline_utc, due_utc, local_label, to_local


def describe_event(cfg: DatasetConfig, ev: dict) -> str:
    kind = ev["type"]
    if kind == "manifest_published":
        exp = sum(m["expected_rows"] for m in ev["regions"].values())
        return f"source manifest published ({len(ev['regions'])} regions, {exp} rows expected)"
    if kind == "partition_loaded":
        return f"{ev['region']} partition loaded: {len(ev['rows'])} rows (load {ev['load_id'].split(':')[-1]})"
    if kind == "late_rows":
        parts = []
        for r in ev["rows"]:
            parts.append(f"{r['order_id']} stamped {r['order_ts_utc']} -> business date "
                         f"{business_date_of(cfg, r['order_ts_utc'])}")
        return "late row(s) arrived: " + "; ".join(parts)
    if kind == "success_marker":
        return f"success marker received (run {ev.get('run_id', '?')})"
    return "scheduled status check"


def describe_action(cfg: DatasetConfig, action: dict, snap: dict) -> str:
    kind = action["action"]
    inc = action.get("incident_id")
    causes = ", ".join(action.get("causes") or [])
    if kind == "pending":
        return f"pending: no success marker yet; deadline {local_label(cfg, deadline_utc(cfg, snap['business_date']))}"
    if kind == "opened":
        return f"opened {inc} ({causes}); alert written to the local outbox"
    if kind == "still_open":
        return f"{inc} still open with the same causes; no new alert"
    if kind == "causes_changed":
        return f"{inc} still open, causes now: {causes}; no new alert"
    if kind == "resolved":
        n = len(cfg.required_regions)
        return f"{inc} resolved: all {n} partitions present, counts and control totals match; recovery alert written"
    if kind == "healthy":
        return "healthy: every check passes"
    return kind


def run_scenario(sc: dict, cfg: DatasetConfig = DEFAULT_CONFIG, db_path: str = ":memory:") -> dict:
    """Run an already-resolved scenario (see ``scenarios.load_scenario``)."""
    engine = Engine(cfg, db_path)
    bd = sc["business_date"]
    steps = []
    for i, batch in enumerate(engine.ingest(sc["events"]), start=1):
        snap = batch.snapshots.get(bd)
        if snap is None:
            continue
        action = next(a for a in batch.actions if a["business_date"] == bd)
        local = to_local(cfg, batch.received_at)
        steps.append(
            {
                "step": i,
                "received_at_utc": batch.received_at,
                "received_at_local": local.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "local_label": f"{local:%H:%M} {local.tzname()}",
                "events": [
                    {
                        "event_id": ev["event_id"],
                        "type": ev["type"],
                        "emitted_at_utc": ev["emitted_at"],
                        **({"region": ev["region"]} if "region" in ev else {}),
                        **({"run_id": ev["run_id"]} if "run_id" in ev else {}),
                        **({"row_count": len(ev["rows"])} if "rows" in ev else {}),
                        "text": describe_event(cfg, ev),
                    }
                    for ev in batch.events
                ],
                "action": action["action"],
                "alert_sent": action["alert_sent"],
                "outcome": describe_action(cfg, action, snap),
                "state": snap,
            }
        )
    return {
        "id": sc["id"],
        "title": sc["title"],
        "question": sc["question"],
        "business_date": bd,
        "timezone": cfg.timezone,
        "due_utc": due_utc(cfg, bd),
        "deadline_utc": deadline_utc(cfg, bd),
        "steps": steps,
        "engine": engine,
    }


def checkpoint_mismatches(result: dict, checkpoints: list[dict]) -> list[str]:
    """Compare hand-written checkpoints with engine output. Empty list = all match."""
    by_time = {s["local_label"][:5]: s for s in result["steps"]}
    problems = []
    for cp in checkpoints:
        step = by_time.get(cp["at_local"])
        if step is None:
            problems.append(f"{result['id']}: no step at {cp['at_local']}")
            continue
        st = step["state"]
        for key in ("status", "open_incident_id", "incidents_opened", "alerts_sent", "causes"):
            if key in cp and st[key] != cp[key]:
                problems.append(f"{result['id']} @ {cp['at_local']}: {key} expected {cp[key]!r}, got {st[key]!r}")
    return problems
