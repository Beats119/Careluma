"""Timezone helpers — one place that knows how times work.

Rule for the whole product:
- The database stores UTC (so a server move or a daylight-saving
  change can never shift an appointment).
- Everything the patient or the clinic sees is in the clinic's local
  timezone (config `clinic.timezone`, default Asia/Kolkata).
- A naive datetime is always interpreted as clinic-local time, never
  as UTC and never as the server's local time.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TZ_NAME = "Asia/Kolkata"


def get_tz(name: str) -> ZoneInfo:
    """Validate a timezone name; error names the bad value."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ValueError(
            f"Invalid timezone {name!r}: not a known IANA timezone name "
            f"(example: 'Asia/Kolkata')."
        ) from None


def ensure_aware(dt: datetime, tz: ZoneInfo | str) -> datetime:
    """Attach the clinic timezone to a naive datetime; convert an
    aware one into the clinic timezone."""
    zone = tz if isinstance(tz, ZoneInfo) else get_tz(tz)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=zone)
    return dt.astimezone(zone)


def to_utc(dt: datetime, tz: ZoneInfo | str = DEFAULT_TZ_NAME) -> datetime:
    """Convert any datetime to aware UTC. Naive input is read as
    clinic-local time."""
    return ensure_aware(dt, tz).astimezone(UTC)


def to_local(dt: datetime, tz: ZoneInfo | str) -> datetime:
    """Convert any datetime to aware clinic-local time."""
    zone = tz if isinstance(tz, ZoneInfo) else get_tz(tz)
    return ensure_aware(dt, zone).astimezone(zone)


def now_in(tz: ZoneInfo | str) -> datetime:
    """Current time, aware, in the given timezone."""
    zone = tz if isinstance(tz, ZoneInfo) else get_tz(tz)
    return datetime.now(zone)
