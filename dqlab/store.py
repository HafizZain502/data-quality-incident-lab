"""SQLite store: schema creation and access to the checked-in SQL files."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .config import DatasetConfig

REPO_ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = REPO_ROOT / "sql"


def read_sql(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")


def connect(cfg: DatasetConfig, path: str | Path = ":memory:") -> sqlite3.Connection:
    """Open (or create) a monitoring database and make sure the schema exists."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(read_sql("schema.sql"))
    conn.executemany(
        "INSERT OR IGNORE INTO required_regions(region) VALUES (?)",
        [(r,) for r in cfg.required_regions],
    )
    conn.commit()
    return conn
