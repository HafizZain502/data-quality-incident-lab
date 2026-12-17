"""Command line entry point: ``python -m dqlab <command>``.

Commands
  demo                     run the headline scenario (west region missing)
  list                     list the sample scenarios
  run <id|path> [--db F]   run one scenario; --db keeps the SQLite file
  check                    run every scenario against its hand-written checkpoints
  export-playground        rebuild data/playground/monitoring.json and manifest.json
  summary <id>             print the optional simulated summary for a scenario
"""
from __future__ import annotations

import argparse
import sys

from .runner import checkpoint_mismatches, run_scenario
from .scenarios import load_scenario, scenario_ids


def _print_run(sc: dict, db: str) -> int:
    result = run_scenario(sc, db_path=db)
    engine = result.pop("engine")
    print(f"{result['title']}")
    print(f"business date {result['business_date']} | due {result['due_utc']} | "
          f"deadline {result['deadline_utc']} | timezone {result['timezone']}")
    print()
    for s in result["steps"]:
        events = "; ".join(e["text"] for e in s["events"])
        print(f"{s['local_label']:<10} {events}")
        print(f"{'':<10} -> {s['outcome']}")
    final = result["steps"][-1]["state"]
    print()
    print(f"final status: {final['status']} | incidents opened: {final['incidents_opened']} | "
          f"alerts written: {final['alerts_sent']}")
    mm = checkpoint_mismatches(result, sc["checkpoints"])
    print("checkpoints: all match" if not mm else "checkpoint mismatches:\n  " + "\n  ".join(mm))
    engine.conn.close()
    return 0 if not mm else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m dqlab", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo")
    sub.add_parser("list")
    run = sub.add_parser("run")
    run.add_argument("scenario")
    run.add_argument("--db", default=":memory:")
    sub.add_parser("check")
    sub.add_parser("export-playground")
    summ = sub.add_parser("summary")
    summ.add_argument("scenario")
    args = parser.parse_args(argv)

    if args.cmd == "demo":
        return _print_run(load_scenario("missing_region_west"), ":memory:")
    if args.cmd == "list":
        for sid in scenario_ids():
            print(f"{sid:<24} {load_scenario(sid)['title']}")
        return 0
    if args.cmd == "run":
        return _print_run(load_scenario(args.scenario), args.db)
    if args.cmd == "check":
        failures = 0
        for sid in scenario_ids():
            sc = load_scenario(sid)
            result = run_scenario(sc)
            result.pop("engine").conn.close()
            mm = checkpoint_mismatches(result, sc["checkpoints"])
            failures += bool(mm)
            print(f"{'ok  ' if not mm else 'FAIL'} {sid}")
            for m in mm:
                print(f"     {m}")
        return 1 if failures else 0
    if args.cmd == "export-playground":
        from .playground import REPO_ROOT, export

        for p in export():
            print(p.relative_to(REPO_ROOT))
        return 0
    if args.cmd == "summary":
        from .summary import simulated_summary

        sys.stdout.write(simulated_summary(load_scenario(args.scenario)))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
