"""All times in the app are Indian Standard Time (IST, UTC+05:30)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app import timeutil


def test_ist_is_five_hours_thirty_minutes_ahead_of_utc():
    assert timeutil.IST.utcoffset(None) == timedelta(hours=5, minutes=30)
    assert str(timeutil.IST) == "IST"


def test_now_is_timezone_aware_ist():
    now = timeutil.now_ist()
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(hours=5, minutes=30)


def test_to_ist_keeps_the_same_instant():
    utc_time = datetime(2026, 11, 17, 9, 0, tzinfo=UTC)
    local = timeutil.to_ist(utc_time)
    assert local == utc_time
    assert (local.hour, local.minute) == (14, 30)


def test_to_ist_refuses_naive_times():
    with pytest.raises(ValueError):
        timeutil.to_ist(datetime(2026, 11, 17, 9, 0))


def test_today_is_the_ist_calendar_date_not_the_utc_one():
    # 20:00 UTC on 17 Nov is already 01:30 on 18 Nov in India.
    late_utc = datetime(2026, 11, 17, 20, 0, tzinfo=UTC)
    assert timeutil.ist_date(late_utc) == date(2026, 11, 18)
    early_utc = datetime(2026, 11, 17, 1, 0, tzinfo=UTC)
    assert timeutil.ist_date(early_utc) == date(2026, 11, 17)


def test_times_are_shown_with_an_ist_label():
    shown = timeutil.format_ist(datetime(2026, 11, 17, 9, 0, tzinfo=UTC))
    assert shown == "17 Nov 2026, 2:30 PM IST"


def test_isoformat_carries_the_plus_0530_offset():
    text = timeutil.to_ist(datetime(2026, 11, 17, 9, 0, tzinfo=UTC)).isoformat()
    assert text.endswith("+05:30")
