"""The current date and time, in the organization's time zone. Tests move them (see tests/conftest.py)."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo("Asia/Jerusalem")  # per organization later (organizations.timezone)


def today() -> date:
    return datetime.now(TIMEZONE).date()


def now() -> datetime:
    return datetime.now(UTC)
