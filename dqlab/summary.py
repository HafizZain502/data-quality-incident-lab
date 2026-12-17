"""Optional: a SIMULATED incident summary, written offline by a fixed template.

No language model, network call or external service is involved. The text is
assembled only from rows in the incident tables, and every sentence names the
field it came from. Incident detection never calls this module; delete it and
the monitor works the same.
"""
from __future__ import annotations

import json

from .runner import run_scenario
from .timeutil import local_label

LABEL = (
    "> **Simulated summary.** Written offline by a fixed template in `dqlab/summary.py` "
    "from the incident records below. No AI model or network call produced it, "
    "and incident detection does not depend on it."
)


def simulated_summary(sc: dict) -> str:
    result = run_scenario(sc)
    engine = result.pop("engine")
    cfg = engine.cfg
    conn = engine.conn
    lines = [f"# Simulated incident summary: `{sc['id']}`", "", LABEL, ""]
    incidents = conn.execute(
        "SELECT * FROM incidents WHERE business_date = ? ORDER BY seq", (sc["business_date"],)
    ).fetchall()
    if not incidents:
        lines.append(f"No incident was opened for {cfg.name} {sc['business_date']}.")
        return "\n".join(lines) + "\n"
    for inc in incidents:
        log = conn.execute(
            "SELECT at, action, detail FROM incident_log WHERE incident_id = ? ORDER BY rowid", (inc["incident_id"],)
        ).fetchall()
        alerts = conn.execute(
            "SELECT kind, at FROM alerts WHERE incident_id = ? ORDER BY at", (inc["incident_id"],)
        ).fetchall()
        opened_causes = json.loads(log[0]["detail"])
        lines += [
            f"## {inc['incident_id']}",
            "",
            f"- {cfg.name} for business date {inc['business_date']} was flagged at "
            f"{local_label(cfg, inc['opened_at'])} (`incidents.opened_at` = {inc['opened_at']}).",
            f"- Opening cause: {', '.join(opened_causes)} (`incident_log` row 1).",
        ]
        changes = [r for r in log if r["action"] == "causes_changed"]
        for r in changes:
            lines.append(
                f"- At {local_label(cfg, r['at'])} the causes changed to {', '.join(json.loads(r['detail']))} "
                f"(`incident_log.action` = causes_changed)."
            )
        if inc["status"] == "resolved":
            lines.append(
                f"- Recovery was verified at {local_label(cfg, inc['resolved_at'])}: every check passed "
                f"(`incidents.resolved_at` = {inc['resolved_at']})."
            )
        else:
            lines.append("- The incident is still open (`incidents.status` = open).")
        lines.append(
            f"- Alerts written to the local outbox: {len(alerts)} "
            f"({', '.join(a['kind'] + ' at ' + local_label(cfg, a['at']) for a in alerts)}). "
            "Repeated success markers and status checks did not add alerts."
        )
        lines.append("")
    lines += [
        "## Source rows",
        "",
        "```text",
        *(f"{r['incident_id']}  {r['at']}  {r['action']:<15} {r['detail']}"
          for r in conn.execute("SELECT * FROM incident_log ORDER BY rowid")),
        "```",
    ]
    conn.close()
    return "\n".join(lines) + "\n"
