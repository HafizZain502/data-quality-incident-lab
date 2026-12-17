import pytest

from dqlab.clock import SimulatedClock
from dqlab.config import DEFAULT_CONFIG as CFG
from dqlab.timeutil import (business_date_of, deadline_utc, due_utc, local_day_bounds_utc,
                            local_wall_time, parse_utc, fmt_utc)
from datetime import date, time


def test_due_and_grace_on_an_ordinary_winter_day():
    # 06:00 EST (UTC-5) on 17 Nov is 11:00 UTC; grace adds 15 minutes.
    assert due_utc(CFG, "2026-11-16") == "2026-11-17T11:00:00Z"
    assert deadline_utc(CFG, "2026-11-16") == "2026-11-17T11:15:00Z"


def test_spring_forward_moves_the_deadline_one_hour_earlier_in_utc():
    assert due_utc(CFG, "2026-03-06") == "2026-03-07T11:00:00Z"  # still EST
    assert due_utc(CFG, "2026-03-07") == "2026-03-08T10:00:00Z"  # EDT from 02:00 on 8 Mar
    assert deadline_utc(CFG, "2026-03-07") == "2026-03-08T10:15:00Z"


def test_fall_back_moves_the_deadline_one_hour_later_in_utc():
    assert due_utc(CFG, "2026-10-30") == "2026-10-31T10:00:00Z"  # EDT
    assert due_utc(CFG, "2026-10-31") == "2026-11-01T11:00:00Z"  # EST from 02:00 on 1 Nov


def test_nonexistent_wall_time_moves_forward_and_ambiguous_takes_first():
    gap = local_wall_time(CFG, date(2026, 3, 8), time(2, 30))
    assert fmt_utc(gap) == "2026-03-08T07:30:00Z" and gap.strftime("%H:%M") == "03:30"
    overlap = local_wall_time(CFG, date(2026, 11, 1), time(1, 30))
    assert fmt_utc(overlap) == "2026-11-01T05:30:00Z"  # first 01:30, still EDT


def test_business_date_uses_local_time_not_utc_date():
    assert business_date_of(CFG, "2026-11-17T04:58:30Z") == "2026-11-16"  # 23:58:30 EST
    assert business_date_of(CFG, "2026-11-17T05:00:00Z") == "2026-11-17"  # local midnight
    assert business_date_of(CFG, "2026-11-16T23:58:30-05:00") == "2026-11-16"


def test_dst_days_have_23_and_25_hours():
    assert local_day_bounds_utc(CFG, "2026-03-08") == ("2026-03-08T05:00:00Z", "2026-03-09T04:00:00Z")
    assert local_day_bounds_utc(CFG, "2026-11-01") == ("2026-11-01T04:00:00Z", "2026-11-02T05:00:00Z")


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValueError):
        parse_utc("2026-11-17T06:15:00")


def test_simulated_clock_only_moves_forward():
    clock = SimulatedClock("2026-11-17T11:00:00Z")
    assert clock.advance_to("2026-11-17T06:15:00-05:00") == "2026-11-17T11:15:00Z"
    with pytest.raises(ValueError):
        clock.advance_to("2026-11-17T11:14:59Z")
