"""Deterministic fictional sales rows and source manifests.

Rows are generated from a seed made of the business date and region, so the
same inputs always produce byte-identical CSV files. Run
``python scripts/generate_sample_data.py`` to rebuild data/sample/.
"""
from __future__ import annotations

import csv
import io
import json
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import DEFAULT_CONFIG, DatasetConfig
from .timeutil import fmt_utc

FIELDS = ["order_id", "region", "order_ts_utc", "amount_cents", "customer_id"]

# Dates with sample rows. 2026-03-07 and 2026-10-31 have their 06:00 deadline on
# a DST-change morning; 2026-11-26 is a planned closure with zero sales.
SALES_DATES = ("2026-03-07", "2026-10-31", "2026-11-16")
ZERO_DATES = ("2026-11-26",)

# The last east order every day is placed at 23:58:30 local time. In UTC that is
# already the next calendar day, which is what the late-event scenario uses.
LATE_EAST_LOCAL = time(23, 58, 30)


def generate_rows(cfg: DatasetConfig, business_date: str, region: str, n: int) -> list[dict]:
    rng = random.Random(f"fernhill:{business_date}:{region}")
    tz = ZoneInfo(cfg.timezone)
    day = date.fromisoformat(business_date)
    opening = datetime.combine(day, time(7, 0)).replace(tzinfo=tz)
    seconds = sorted(rng.randrange(0, 15 * 3600) for _ in range(n))  # 07:00-22:00 local
    rows = []
    for i, offset in enumerate(seconds, start=1):
        local = opening + timedelta(seconds=offset)
        if region == "east" and i == n:
            local = datetime.combine(day, LATE_EAST_LOCAL).replace(tzinfo=tz)
        rows.append(
            {
                "order_id": f"{region[0].upper()}-{business_date.replace('-', '')}-{i:04d}",
                "region": region,
                "order_ts_utc": fmt_utc(local),
                "amount_cents": rng.randint(450, 18950),
                "customer_id": None if rng.random() < 0.06 else f"C{rng.randint(10000, 99999)}",
            }
        )
    return rows


def rows_for_date(cfg: DatasetConfig, business_date: str) -> list[dict]:
    rows: list[dict] = []
    for region in cfg.required_regions:
        rows += generate_rows(cfg, business_date, region, cfg.typical_rows[region])
    return rows


def rows_to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow({k: "" if r[k] is None else r[k] for k in FIELDS})
    return buf.getvalue()


def read_csv_rows(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        out = []
        for r in csv.DictReader(fh):
            out.append(
                {
                    "order_id": r["order_id"] or None,
                    "region": r["region"],
                    "order_ts_utc": r["order_ts_utc"] or None,
                    "amount_cents": int(r["amount_cents"]) if r["amount_cents"] != "" else None,
                    "customer_id": r["customer_id"] or None,
                }
            )
        return out


def manifest_for(cfg: DatasetConfig, business_date: str, rows: list[dict]) -> dict:
    regions = {}
    for region in cfg.required_regions:
        mine = [r for r in rows if r["region"] == region]
        regions[region] = {
            "expected_rows": len(mine),
            "control_total_cents": sum(r["amount_cents"] for r in mine),
        }
    return {"dataset": cfg.name, "business_date": business_date, "regions": regions}


def write_sample_files(sample_dir: Path, cfg: DatasetConfig = DEFAULT_CONFIG) -> list[Path]:
    written = []
    (sample_dir / "sales").mkdir(parents=True, exist_ok=True)
    (sample_dir / "manifests").mkdir(parents=True, exist_ok=True)
    for d in SALES_DATES + ZERO_DATES:
        rows = rows_for_date(cfg, d) if d in SALES_DATES else []
        if d in SALES_DATES:
            p = sample_dir / "sales" / f"{d}.csv"
            p.write_text(rows_to_csv(rows), encoding="utf-8")
            written.append(p)
        m = sample_dir / "manifests" / f"{cfg.name}_{d}.json"
        m.write_text(json.dumps(manifest_for(cfg, d, rows), indent=2) + "\n", encoding="utf-8")
        written.append(m)
    return written
