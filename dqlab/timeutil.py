"""Time helpers: UTC parsing, business dates and DST-aware due times.

All instants are stored and compared as UTC strings of the form
``YYYY-MM-DDTHH:MM:SSZ``. That format sorts lexically in time order, so SQLite
and JavaScript can compare them as plain strings.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import DatasetConfig

UTC = timezone.utc


def parse_utc(value: str) -> datetime:
    """Parse an ISO-8601 instant. A trailing ``Z`` or an explicit offset is required."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp has no UTC offset: {value!r}")
    return parsed.astimezone(UTC)


def fmt_utc(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("naive datetime; attach a timezone first")
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalise_utc(value: str) -> str:
    """Re-format any offset timestamp as canonical UTC ``...Z``."""
    return fmt_utc(parse_utc(value))


def local_wall_time(cfg: DatasetConfig, business_day: date, wall) -> datetime:
    """Resolve a local wall-clock time on a given day to an aware datetime.

    Rules (documented in docs/rules.md):
    * a wall time that does not exist (spring-forward gap) moves forward by the
      size of the gap, e.g. 02:30 becomes 03:30 local;
    * a wall time that occurs twice (fall-back overlap) uses the first
      occurrence, i.e. the earlier UTC instant.
    """
    tz = ZoneInfo(cfg.timezone)
    naive = datetime.combine(business_day, wall)
    candidate = naive.replace(tzinfo=tz, fold=0)
    # Round-trip through UTC: a non-existent wall time comes back shifted forward.
    return candidate.astimezone(UTC).astimezone(tz)


def due_utc(cfg: DatasetConfig, business_date: str) -> str:
    """UTC instant when the load for ``business_date`` is due (local time on D + 1)."""
    run_day = date.fromisoformat(business_date) + timedelta(days=1)
    return fmt_utc(local_wall_time(cfg, run_day, cfg.due_local))


def deadline_utc(cfg: DatasetConfig, business_date: str) -> str:
    """Due time plus grace. Grace is elapsed time, so it is added in UTC."""
    return fmt_utc(parse_utc(due_utc(cfg, business_date)) + timedelta(minutes=cfg.grace_minutes))


def business_date_of(cfg: DatasetConfig, instant_utc: str) -> str:
    """Local calendar date of an instant: the partition a row belongs to."""
    return parse_utc(instant_utc).astimezone(ZoneInfo(cfg.timezone)).date().isoformat()


def to_local(cfg: DatasetConfig, instant_utc: str) -> datetime:
    return parse_utc(instant_utc).astimezone(ZoneInfo(cfg.timezone))


def local_label(cfg: DatasetConfig, instant_utc: str) -> str:
    """Short human label such as ``06:15 EST``."""
    local = to_local(cfg, instant_utc)
    return f"{local:%H:%M} {local.tzname()}"


def local_day_bounds_utc(cfg: DatasetConfig, business_date: str) -> tuple[str, str]:
    """[start, end) of a local business day in UTC. DST days are 23 or 25 hours."""
    tz = ZoneInfo(cfg.timezone)
    day = date.fromisoformat(business_date)
    start = datetime.combine(day, datetime.min.time()).replace(tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time()).replace(tzinfo=tz)
    return fmt_utc(start), fmt_utc(end)
