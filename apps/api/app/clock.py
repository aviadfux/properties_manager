"""The current date, in the organization's time zone. Tests move it (see tests/conftest.py)."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo("Asia/Jerusalem")  # per organization later (organizations.timezone)


def today() -> date:
    return datetime.now(TIMEZONE).date()
