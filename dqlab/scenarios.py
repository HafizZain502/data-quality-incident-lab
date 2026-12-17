"""Scenario definitions: event logs for one simulated morning each.

Each scenario is written to data/sample/scenarios/<id>.json by
``scripts/generate_sample_data.py``. Row payloads are stored as references to
the checked-in CSV files (``rows_ref``) to keep the logs small; ``load_scenario``
resolves them.

Every scenario carries hand-written ``checkpoints``: the status, open incident
and alert count a reader should expect after the batch received at that local
time. They are typed in here, not computed by the engine, and the tests compare
the engine against them.
"""
from __future__ import annotations

import copy
import json
from datetime import date, time, timedelta
from pathlib import Path

from .config import DEFAULT_CONFIG, DatasetConfig
from .sample_data import read_csv_rows
from .timeutil import fmt_utc, local_wall_time

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = REPO_ROOT / "data" / "sample"
SCENARIO_DIR = SAMPLE_DIR / "scenarios"

DEMO_DATE = "2026-11-16"
INC = "DQ-daily_sales-20261116-01"


class _Log:
    """Small builder that turns local run-morning times into UTC event lines."""

    def __init__(self, business_date: str, cfg: DatasetConfig = DEFAULT_CONFIG):
        self.cfg = cfg
        self.bd = business_date
        self.run_day = date.fromisoformat(business_date) + timedelta(days=1)
        self.events: list[dict] = []
        self.n = 0

    def at(self, hhmm: str) -> str:
        parts = [int(x) for x in hhmm.split(":")]
        wall = time(parts[0], parts[1], parts[2] if len(parts) > 2 else 0)
        return fmt_utc(local_wall_time(self.cfg, self.run_day, wall))

    def add(self, kind: str, received: str, emitted: str | None = None, **payload) -> dict:
        self.n += 1
        ev = {
            "event_id": f"{self.bd.replace('-', '')}-{self.n:03d}",
            "type": kind,
            "emitted_at": self.at(emitted or received),
            "received_at": self.at(received),
        }
        if kind != "late_rows":
            ev["business_date"] = self.bd
        ev.update(payload)
        self.events.append(ev)
        return ev

    def manifest(self, received: str = "05:40") -> dict:
        return self.add("manifest_published", received, emitted=_minus(received),
                        manifest_ref=f"manifests/{self.cfg.name}_{self.bd}.json")

    def partition(self, region: str, received: str, limit: int | None = None, load: str = "a",
                  emitted: str | None = None, empty: bool = False) -> dict:
        ref = None if empty else {"file": f"sales/{self.bd}.csv", "region": region}
        if ref is not None and limit is not None:
            ref["limit"] = limit
        payload = {"region": region, "load_id": f"{self.bd}:{region}:{load}"}
        if empty:
            payload["rows"] = []
        else:
            payload["rows_ref"] = ref
        return self.add("partition_loaded", received, emitted=emitted or _minus(received), **payload)

    def marker(self, received: str, run_id: str = "r1", emitted: str | None = None) -> dict:
        return self.add("success_marker", received, emitted=emitted or received, run_id=run_id)

    def tick(self, received: str) -> dict:
        return self.add("tick", received)


def _minus(hhmm: str) -> str:
    h, m = (int(x) for x in hhmm.split(":")[:2])
    total = h * 60 + m - 1
    return f"{total // 60:02d}:{total % 60:02d}"


def _cp(at: str, status: str, incident: str | None, opened: int, alerts: int, causes: list[str] | None = None) -> dict:
    cp = {"at_local": at, "status": status, "open_incident_id": incident, "incidents_opened": opened, "alerts_sent": alerts}
    if causes is not None:
        cp["causes"] = causes
    return cp


LOAD_TIMES = {"north": "05:48", "south": "05:52", "east": "05:58", "west": "06:05"}


def missing_region(region: str) -> dict:
    """The headline demo when region == 'west'. One region is absent at the
    success marker, a repeat marker follows, a partial reload is rejected, and
    a full reload verifies recovery."""
    log = _Log(DEMO_DATE)
    log.manifest()
    for r in ("north", "south", "east", "west"):
        if r != region:
            log.partition(r, LOAD_TIMES[r] if LOAD_TIMES[r] < "06:00" else "05:59")
    log.tick("06:14")
    log.marker("06:15", "r1")
    log.marker("06:20", "r1")
    partial = DEFAULT_CONFIG.typical_rows[region] * 7 // 10
    log.partition(region, "06:22", limit=partial, load="b")
    log.partition(region, "06:25", load="c", emitted="06:24:30")
    log.marker("06:25", "r2", emitted="06:24:50")
    return {
        "id": f"missing_region_{region}",
        "title": f"{region.title()} region missing at the success marker",
        "question": f"The job reported success at 06:15, but did {region} load?",
        "business_date": DEMO_DATE,
        "events": log.events,
        "checkpoints": [
            _cp("05:40", "pending", None, 0, 0),
            _cp("06:14", "pending", None, 0, 0, []),
            _cp("06:15", "incident_open", INC, 1, 1, [f"partition_missing:{region}"]),
            _cp("06:20", "incident_open", INC, 1, 1, [f"partition_missing:{region}"]),
            _cp("06:22", "incident_open", INC, 1, 1,
                [f"row_count_mismatch:{region}", f"reconciliation_out_of_tolerance:{region}"]),
            _cp("06:25", "healthy", None, 1, 2, []),
        ],
    }


def on_time_clean() -> dict:
    log = _Log(DEMO_DATE)
    log.manifest()
    for r in ("north", "south", "east", "west"):
        log.partition(r, LOAD_TIMES[r])
    log.tick("06:08")
    log.marker("06:10")
    return {
        "id": "on_time_clean",
        "title": "Baseline: every region loads before the deadline",
        "question": "What does a normal morning look like?",
        "business_date": DEMO_DATE,
        "events": log.events,
        "checkpoints": [
            _cp("06:08", "pending", None, 0, 0, []),
            _cp("06:10", "healthy", None, 0, 0, []),
        ],
    }


def pause_retry() -> dict:
    log = _Log(DEMO_DATE)
    log.manifest()
    log.partition("north", "05:48")
    log.partition("south", "05:52")
    log.tick("06:14")
    log.tick("06:16")
    log.tick("06:20")
    log.partition("east", "06:28")
    log.partition("west", "06:29")
    log.marker("06:30", "r2")
    return {
        "id": "pause_retry",
        "title": "Upstream job paused after two regions, then retried",
        "question": "Nothing failed loudly. When should someone be told?",
        "business_date": DEMO_DATE,
        "events": log.events,
        "checkpoints": [
            _cp("06:14", "pending", None, 0, 0, []),
            _cp("06:16", "incident_open", INC, 1, 1, ["freshness_missed"]),
            _cp("06:20", "incident_open", INC, 1, 1, ["freshness_missed"]),
            _cp("06:29", "incident_open", INC, 1, 1, ["freshness_missed"]),
            _cp("06:30", "healthy", None, 1, 2, []),
        ],
    }


def low_row_count() -> dict:
    log = _Log(DEMO_DATE)
    log.manifest()
    for r in ("north", "south", "west"):
        log.partition(r, LOAD_TIMES[r])
    log.partition("east", "05:58", limit=1)
    log.marker("06:15")
    log.partition("east", "06:25", load="b")
    log.marker("06:26", "r2")
    return {
        "id": "low_row_count",
        "title": "Contrast: four regions present, east has 1 row of 100",
        "question": "All four partitions exist. Is the day complete?",
        "business_date": DEMO_DATE,
        "events": log.events,
        "checkpoints": [
            _cp("06:15", "incident_open", INC, 1, 1,
                ["row_count_mismatch:east", "reconciliation_out_of_tolerance:east"]),
            # The reload alone verifies recovery; the later r2 marker is a retry
            # signal and must not produce another alert.
            _cp("06:25", "healthy", None, 1, 2, []),
            _cp("06:26", "healthy", None, 1, 2, []),
        ],
    }


def zero_activity_day() -> dict:
    log = _Log("2026-11-26")
    log.manifest()
    for r in ("north", "south", "east", "west"):
        log.partition(r, LOAD_TIMES[r], empty=True)
    log.marker("06:10")
    return {
        "id": "zero_activity_day",
        "title": "Planned closure: zero sales in every region",
        "question": "Every partition is empty. Is that an outage?",
        "business_date": "2026-11-26",
        "events": log.events,
        "checkpoints": [
            _cp("06:05", "pending", None, 0, 0, []),
            _cp("06:10", "healthy", None, 0, 0, []),
        ],
    }


def manifest_unavailable() -> dict:
    log = _Log(DEMO_DATE)
    for r in ("north", "south", "east", "west"):
        log.partition(r, LOAD_TIMES[r])
    log.marker("06:15")
    log.tick("06:30")
    log.manifest("06:40")
    return {
        "id": "manifest_unavailable",
        "title": "Source manifest unavailable",
        "question": "All four regions loaded, but there is nothing to count them against.",
        "business_date": DEMO_DATE,
        "events": log.events,
        "checkpoints": [
            _cp("06:15", "incident_open", INC, 1, 1, ["manifest_unavailable"]),
            _cp("06:30", "incident_open", INC, 1, 1, ["manifest_unavailable"]),
            _cp("06:40", "healthy", None, 1, 2, []),
        ],
    }


def late_event_timezone() -> dict:
    log = _Log(DEMO_DATE)
    log.manifest()
    for r in ("north", "south", "west"):
        log.partition(r, LOAD_TIMES[r])
    log.partition("east", "05:58", limit=99)
    log.marker("06:10")
    # The 100th east order was placed at 23:58:30 local on 16 Nov (04:58:30 UTC
    # on 17 Nov) and its log line arrives at 06:12 local.
    ev = log.add("late_rows", "06:12", load_id=f"{DEMO_DATE}:east:late",
                 rows_ref={"file": f"sales/{DEMO_DATE}.csv", "order_ids": ["E-20261116-0100"]})
    ev["emitted_at"] = "2026-11-17T04:58:30Z"
    return {
        "id": "late_event_timezone",
        "title": "A late order near midnight belongs to the previous local day",
        "question": "An order stamped 04:58 UTC on 17 Nov arrives late. Which day is it?",
        "business_date": DEMO_DATE,
        "events": log.events,
        "checkpoints": [
            _cp("06:10", "incident_open", INC, 1, 1,
                ["row_count_mismatch:east", "reconciliation_out_of_tolerance:east"]),
            _cp("06:12", "healthy", None, 1, 2, []),
        ],
    }


def out_of_order_batch() -> dict:
    log = _Log(DEMO_DATE)
    log.manifest()
    for r in ("north", "south", "east"):
        log.partition(r, LOAD_TIMES[r])
    # One log batch received at 06:10. In the file the marker line comes first,
    # but it was emitted after the west partition finished loading.
    log.marker("06:10", emitted="06:09:30")
    log.partition("west", "06:10", emitted="06:08")
    return {
        "id": "out_of_order_batch",
        "title": "Out-of-order log lines in one delivery",
        "question": "The success line is written before the west load line. Is west missing?",
        "business_date": DEMO_DATE,
        "events": log.events,
        "checkpoints": [
            _cp("05:58", "pending", None, 0, 0, []),
            _cp("06:10", "healthy", None, 0, 0, []),
        ],
    }


def dst_case(business_date: str, sid: str, title: str) -> dict:
    log = _Log(business_date)
    log.manifest()
    for r in ("north", "south", "east", "west"):
        log.partition(r, LOAD_TIMES[r])
    log.tick("06:14")
    log.tick("06:16")
    log.marker("06:20")
    inc = f"DQ-daily_sales-{business_date.replace('-', '')}-01"
    return {
        "id": sid,
        "title": title,
        "question": "Is the 06:15 local deadline computed in the right UTC offset?",
        "business_date": business_date,
        "events": log.events,
        "checkpoints": [
            _cp("06:14", "pending", None, 0, 0, []),
            _cp("06:16", "incident_open", inc, 1, 1, ["freshness_missed"]),
            _cp("06:20", "healthy", None, 1, 2, []),
        ],
    }


def all_scenarios() -> list[dict]:
    return [
        missing_region("west"),
        missing_region("north"),
        missing_region("south"),
        missing_region("east"),
        on_time_clean(),
        pause_retry(),
        low_row_count(),
        zero_activity_day(),
        manifest_unavailable(),
        late_event_timezone(),
        out_of_order_batch(),
        dst_case("2026-03-07", "dst_spring_forward",
                 "Deadline on the spring-forward morning (8 Mar 2026, EDT begins)"),
        dst_case("2026-10-31", "dst_fall_back",
                 "Deadline on the fall-back morning (1 Nov 2026, EST resumes)"),
    ]


def write_scenarios(out_dir: Path = SCENARIO_DIR) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for sc in all_scenarios():
        p = out_dir / f"{sc['id']}.json"
        p.write_text(json.dumps(sc, indent=2) + "\n", encoding="utf-8")
        written.append(p)
    return written


def scenario_ids(scenario_dir: Path = SCENARIO_DIR) -> list[str]:
    return sorted(p.stem for p in scenario_dir.glob("*.json"))


def load_scenario(name_or_path: str, sample_dir: Path = SAMPLE_DIR) -> dict:
    """Read a scenario file and resolve every ``rows_ref`` and ``manifest_ref``."""
    path = Path(name_or_path)
    if not path.suffix:
        path = sample_dir / "scenarios" / f"{name_or_path}.json"
    sc = json.loads(path.read_text(encoding="utf-8"))
    return resolve_scenario(sc, sample_dir)


def resolve_scenario(sc: dict, sample_dir: Path = SAMPLE_DIR) -> dict:
    sc = copy.deepcopy(sc)
    cache: dict[str, list[dict]] = {}
    for ev in sc["events"]:
        ref = ev.pop("rows_ref", None)
        if ref is not None:
            if ref["file"] not in cache:
                cache[ref["file"]] = read_csv_rows(sample_dir / ref["file"])
            rows = cache[ref["file"]]
            if "order_ids" in ref:
                wanted = set(ref["order_ids"])
                rows = [r for r in rows if r["order_id"] in wanted]
            else:
                rows = [r for r in rows if r["region"] == ref["region"]]
                rows.sort(key=lambda r: (r["order_ts_utc"] or "", r["order_id"] or ""))
                if "limit" in ref:
                    rows = rows[: ref["limit"]]
            ev["rows"] = copy.deepcopy(rows)
            ev["rows_summary"] = {"file": ref["file"], "count": len(rows)}
        mref = ev.pop("manifest_ref", None)
        if mref is not None:
            manifest = json.loads((sample_dir / mref).read_text(encoding="utf-8"))
            ev["regions"] = manifest["regions"]
    return sc
