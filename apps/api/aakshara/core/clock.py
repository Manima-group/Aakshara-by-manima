"""Institution clock. All V4 tenants operate on India Standard Time, so "today" for attendance, gate passes,
clinic day books, fees and periods is the IST calendar date, not the server's (UTC) date. Between 18:30 and
24:00 UTC the two differ by a day."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

INSTITUTION_TZ = ZoneInfo("Asia/Kolkata")


def institution_today() -> date:
    return datetime.now(INSTITUTION_TZ).date()
