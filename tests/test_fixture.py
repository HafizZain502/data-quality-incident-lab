"""Playground fixture, sample data and offline guarantees."""
import json
import re
from pathlib import Path

from dqlab.playground import PLAYGROUND_DIR, build_fixture, build_manifest, dump, input_hashes
from dqlab.sample_data import write_sample_files
from dqlab.scenarios import SAMPLE_DIR, all_scenarios

ROOT = Path(__file__).resolve().parent.parent


def test_committed_fixture_is_current(tmp_path):
    committed = (PLAYGROUND_DIR / "monitoring.json").read_text(encoding="utf-8")
    assert dump(build_fixture()) == committed, "run: python -m dqlab export-playground"


def test_manifest_hashes_match_current_inputs():
    manifest = json.loads((PLAYGROUND_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["inputs_sha256"] == input_hashes(), "run: python -m dqlab export-playground"
    fixture = json.loads((PLAYGROUND_DIR / "monitoring.json").read_text(encoding="utf-8"))
    assert manifest == build_manifest(PLAYGROUND_DIR / "monitoring.json", fixture)


def test_fixture_covers_playground_controls():
    fixture = json.loads((PLAYGROUND_DIR / "monitoring.json").read_text(encoding="utf-8"))
    ids = {s["id"] for s in fixture["scenarios"]}
    controls = fixture["controls"]
    assert set(controls["remove_region"].values()) <= ids and len(controls["remove_region"]) == 4
    assert {"pause_retry", "low_row_count", "missing_region_west"} <= ids
    west = next(s for s in fixture["scenarios"] if s["id"] == "missing_region_west")
    assert [s["state"]["status"] for s in west["steps"]][-4:] == [
        "incident_open", "incident_open", "incident_open", "healthy"]
    assert fixture["config"]["due_local"] == "06:00" and fixture["config"]["grace_minutes"] == 15


def test_sample_data_regenerates_byte_for_byte(tmp_path):
    for p in write_sample_files(tmp_path):
        rel = p.relative_to(tmp_path)
        assert p.read_bytes() == (SAMPLE_DIR / rel).read_bytes(), rel
    for sc in all_scenarios():
        committed = json.loads((SAMPLE_DIR / "scenarios" / f"{sc['id']}.json").read_text(encoding="utf-8"))
        assert committed == sc


def test_sample_manifest_values():
    m = json.loads((SAMPLE_DIR / "manifests" / "daily_sales_2026-11-16.json").read_text(encoding="utf-8"))
    assert {r: v["expected_rows"] for r, v in m["regions"].items()} == {"east": 100, "north": 120, "south": 95, "west": 80}


def test_source_makes_no_network_calls_and_never_reads_the_wall_clock():
    banned = re.compile(r"^\s*(import|from)\s+(socket|urllib|http|requests|smtplib|ssl|asyncio)\b|"
                        r"datetime\.now|datetime\.utcnow|time\.time\(|date\.today", re.M)
    for path in sorted((ROOT / "dqlab").glob("*.py")):
        assert not banned.search(path.read_text(encoding="utf-8")), path.name


def test_core_does_not_depend_on_the_simulated_summary():
    for name in ("engine.py", "checks.py", "runner.py", "playground.py", "store.py"):
        assert "summary" not in (ROOT / "dqlab" / name).read_text(encoding="utf-8"), name


def test_simulated_summary_example_is_current_and_labelled():
    from dqlab.scenarios import load_scenario
    from dqlab.summary import LABEL, simulated_summary

    text = simulated_summary(load_scenario("missing_region_west"))
    assert LABEL in text and "No AI model or network call" in text
    assert text == (ROOT / "examples" / "simulated_summary.md").read_text(encoding="utf-8")
