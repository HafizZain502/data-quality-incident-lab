"""Rebuild data/sample/ (sales CSVs, manifests, scenario logs). Deterministic.

Usage: python scripts/generate_sample_data.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dqlab.sample_data import write_sample_files  # noqa: E402
from dqlab.scenarios import write_scenarios  # noqa: E402

if __name__ == "__main__":
    paths = write_sample_files(ROOT / "data" / "sample") + write_scenarios()
    for p in paths:
        print(p.relative_to(ROOT))
