"""All times in the app are Indian Standard Time (IST, UTC+05:30).

India has no daylight saving, so a fixed +05:30 offset is exact, and it needs no timezone
database on the machine. This is the only module that defines IST; everything else imports it.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist() -> datetime:
    return datetime.now(IST)


def to_ist(value: datetime) -> datetime:
    """The same instant, expressed in IST. Naive times are refused."""
    if value.tzinfo is None:
        raise ValueError("Times must carry a timezone.")
    return value.astimezone(IST)


def ist_date(value: datetime) -> date:
    """The calendar date in India, which can differ from the date in other zones."""
    return to_ist(value).date()


def format_ist(value: datetime) -> str:
    """For people to read, for example '17 Nov 2026, 2:30 PM IST'."""
    local = to_ist(value)
    hour = local.hour % 12 or 12
    suffix = "AM" if local.hour < 12 else "PM"
    return f"{local.day} {local:%b %Y}, {hour}:{local:%M} {suffix} IST"
