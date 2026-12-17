"""Export the browser fixture used by the analytics-playground companion.

``python -m dqlab export-playground`` writes:

* data/playground/monitoring.json - every scenario's event timeline with the
  engine's state after each batch, plus the hand-written checkpoints;
* data/playground/manifest.json - SHA-256 of every input file and of the
  fixture, and the expected final result of each scenario.

A browser can either look states up in the fixture or recompute them with the
rules in docs/rules.md; both must agree.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .config import DEFAULT_CONFIG, DatasetConfig
from .runner import run_scenario
from .scenarios import REPO_ROOT, SCENARIO_DIR, load_scenario, scenario_ids

PLAYGROUND_DIR = REPO_ROOT / "data" / "playground"
SCHEMA_VERSION = 1
INPUT_GLOBS = ("dqlab/*.py", "sql/*.sql", "sql/checks/*.sql", "data/sample/**/*.csv", "data/sample/**/*.json")


def _compact_state(state: dict) -> dict:
    checks = {}
    for name, res in state["checks"].items():
        item = {"status": res["status"]}
        for key in ("missing_regions", "mismatches", "duplicates", "null_counts", "out_of_tolerance",
                    "first_marker_utc", "deadline_utc", "reason"):
            if key in res and res[key] not in (None, [], {}):
                item[key] = res[key]
        checks[name] = item
    return {
        "status": state["status"],
        "causes": state["causes"],
        "open_incident_id": state["open_incident_id"],
        "incidents_opened": state["incidents_opened"],
        "alerts_sent": state["alerts_sent"],
        "incidents": state["incidents"],
        "regions": state["regions"],
        "checks": checks,
    }


def build_fixture(cfg: DatasetConfig = DEFAULT_CONFIG) -> dict:
    scenarios = []
    for sid in scenario_ids():
        sc = load_scenario(sid)
        result = run_scenario(sc, cfg)
        result.pop("engine").conn.close()
        steps = []
        for s in result["steps"]:
            new_alerts = [a for a in s["state"]["alerts"] if a["at"] == s["received_at_utc"]]
            steps.append({k: v for k, v in s.items() if k != "state"} | {
                "alerts_written": new_alerts,
                "state": _compact_state(s["state"]),
            })
        result["steps"] = steps
        result["checkpoints"] = sc["checkpoints"]
        scenarios.append(result)
    return {
        "schema_version": SCHEMA_VERSION,
        "description": (
            "Simulated monitoring day for the fictional Fernhill Provisions daily_sales dataset. "
            "All data is synthetic. States are precomputed by the Python engine in data-quality-incident-lab."
        ),
        "refresh_command": "python -m dqlab export-playground",
        "rules_doc": "docs/rules.md",
        "config": {
            "dataset": cfg.name,
            "timezone": cfg.timezone,
            "required_regions": list(cfg.required_regions),
            "due_local": cfg.due_local.strftime("%H:%M"),
            "grace_minutes": cfg.grace_minutes,
            "tolerance_abs_cents": cfg.tolerance_abs_cents,
            "tolerance_bps": cfg.tolerance_bps,
            "non_null_fields": list(cfg.non_null_fields),
        },
        "controls": {
            "headline": "missing_region_west",
            "remove_region": {r: f"missing_region_{r}" for r in cfg.required_regions},
            "pause_retry": "pause_retry",
            "contrast": "low_row_count",
        },
        "scenarios": scenarios,
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def input_hashes() -> dict[str, str]:
    files = sorted({p for g in INPUT_GLOBS for p in REPO_ROOT.glob(g) if p.is_file()})
    return {p.relative_to(REPO_ROOT).as_posix(): _sha256(p) for p in files}


def build_manifest(fixture_path: Path, fixture: dict) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "source_repository": "data-quality-incident-lab",
        "refresh_command": "python -m dqlab export-playground",
        "fixture": {"path": "data/playground/monitoring.json", "sha256": _sha256(fixture_path)},
        "inputs_sha256": input_hashes(),
        "expected_results": {
            sc["id"]: {
                "final_status": sc["steps"][-1]["state"]["status"],
                "incidents_opened": sc["steps"][-1]["state"]["incidents_opened"],
                "alerts_sent": sc["steps"][-1]["state"]["alerts_sent"],
                "incident_ids": [i["incident_id"] for i in sc["steps"][-1]["state"]["incidents"]],
                "steps": len(sc["steps"]),
            }
            for sc in fixture["scenarios"]
        },
    }


def dump(obj: dict) -> str:
    return json.dumps(obj, indent=1, ensure_ascii=False) + "\n"


def export(out_dir: Path = PLAYGROUND_DIR) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    fixture = build_fixture()
    fixture_path = out_dir / "monitoring.json"
    fixture_path.write_text(dump(fixture), encoding="utf-8")
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(dump(build_manifest(fixture_path, fixture)), encoding="utf-8")
    return fixture_path, manifest_path


__all__ = ["build_fixture", "build_manifest", "export", "input_hashes", "dump", "SCENARIO_DIR"]
