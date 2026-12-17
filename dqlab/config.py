"""Monitoring configuration for the fictional business used throughout the lab.

Fernhill Provisions is an invented food distributor. It sells in four regions and
publishes one `daily_sales` dataset per business date. Nothing here describes a
real company, system or set of figures.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time


@dataclass(frozen=True)
class DatasetConfig:
    name: str = "daily_sales"
    business_name: str = "Fernhill Provisions (fictional)"
    # Local business timezone. Business dates, due times and grace windows are
    # all defined in this zone, then converted to UTC for comparison.
    timezone: str = "America/New_York"
    # Partitions that must exist before the day can be called complete.
    required_regions: tuple[str, ...] = ("east", "north", "south", "west")
    # The load for business date D is due at this local time on D + 1.
    due_local: time = time(6, 0)
    grace_minutes: int = 15
    # Reconciliation tolerance on the control total, per region:
    # |actual - expected| <= max(abs_cents, expected * bps / 10000)
    tolerance_abs_cents: int = 100
    tolerance_bps: int = 50
    # Business fields that must never be null. customer_id is allowed to be
    # null because guest orders have no customer record.
    non_null_fields: tuple[str, ...] = ("order_id", "order_ts_utc", "amount_cents")
    # Row counts used by the sample-data generator for an ordinary day.
    typical_rows: dict[str, int] = field(
        default_factory=lambda: {"east": 100, "north": 120, "south": 95, "west": 80}
    )


DEFAULT_CONFIG = DatasetConfig()
