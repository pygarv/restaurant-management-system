"""Business-day helpers. All storage is UTC; outlets live in their own time zone."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.db import utcnow

# Service often runs past midnight, so the business day rolls over at 05:00 local time.
ROLLOVER = time(5, 0)


def business_date(tz: str, at: datetime | None = None) -> date:
    local = (at or utcnow()).astimezone(ZoneInfo(tz))
    return (local - timedelta(hours=ROLLOVER.hour, minutes=ROLLOVER.minute)).date()


def business_day_bounds(tz: str, day: date) -> tuple[datetime, datetime]:
    zone = ZoneInfo(tz)
    start = datetime.combine(day, ROLLOVER, tzinfo=zone)
    return start, start + timedelta(days=1)


def financial_year(day: date) -> str:
    """Indian financial year label, for example 2026-27."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{str(start + 1)[2:]}"
