"""Appointment slots: what times can a patient book?

Slots are generated from the clinic config (working days, work hours,
slot length) and filtered against already-booked appointments, so a
slot is offered only if it is really free for that doctor.

All datetimes here are timezone-aware, in the clinic's timezone
(``clinic.timezone``). A naive ``now`` is read as clinic-local time.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .config import ClinicConfig
from .db import Store
from .timeutil import DEFAULT_TZ_NAME, ensure_aware, get_tz, now_in

WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
    "mon": 0, "tue": 1, "tues": 1, "wed": 2, "thu": 3, "thur": 3,
    "thurs": 3, "fri": 4, "sat": 5, "sun": 6,
}

_TIME_RE = re.compile(
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>[ap]\.?m\.?)?",
    re.IGNORECASE,
)
_DATE_RE = re.compile(r"(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})")


def _parse_hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def clinic_tz(clinic: ClinicConfig) -> ZoneInfo:
    return get_tz(clinic.timezone)


def slots_for_day(clinic: ClinicConfig, day: date) -> list[datetime]:
    """All slot start times for one day (ignores existing bookings).
    Aware datetimes in the clinic's timezone; [] on a closed day."""
    if day.weekday() not in clinic.working_days:
        return []
    tz = clinic_tz(clinic)
    start = datetime.combine(day, _parse_hhmm(clinic.work_start), tzinfo=tz)
    end = datetime.combine(day, _parse_hhmm(clinic.work_end), tzinfo=tz)
    step = timedelta(minutes=clinic.slot_minutes)
    slots, current = [], start
    while current + step <= end:
        slots.append(current)
        current += step
    return slots


def available_slots(
    clinic: ClinicConfig, store: Store, day: date, doctor: str
) -> list[datetime]:
    """Free slot start times for one doctor on one day."""
    free = []
    for slot in slots_for_day(clinic, day):
        slot_end = slot + timedelta(minutes=clinic.slot_minutes)
        if not store._overlaps(doctor, slot, slot_end):
            free.append(slot)
    return free


def next_available(
    clinic: ClinicConfig, store: Store, doctor: str,
    start_from: datetime | None = None, days_ahead: int = 7,
) -> list[datetime]:
    """The next few free slots for a doctor, starting tomorrow at the
    earliest (same-day bookings need a time in the future)."""
    tz = clinic_tz(clinic)
    now = ensure_aware(start_from, tz) if start_from else now_in(tz)
    found: list[datetime] = []
    for offset in range(days_ahead):
        day = (now + timedelta(days=offset)).date()
        for slot in available_slots(clinic, store, day, doctor):
            if slot > now:
                found.append(slot)
                if len(found) >= 5:
                    return found
    return found


def parse_preferred_time(
    text: str, now: datetime | None = None,
    tz: ZoneInfo | str = DEFAULT_TZ_NAME,
) -> datetime | None:
    """Understand how patients actually say a time.

    Accepts: "tomorrow 10:30", "today 4pm", "monday 11:00", "10:30",
    "2026-11-10 10:30", "next friday 9am". A bare time means the next
    occurrence of that time (today if still ahead, else tomorrow).
    Returns an aware datetime in the clinic timezone, or None when no
    time can be understood.
    """
    zone = tz if isinstance(tz, ZoneInfo) else get_tz(tz)
    now = ensure_aware(now, zone) if now else now_in(zone)
    lowered = text.lower()

    # Pull an ISO date out first: without this, the time pattern would
    # match the year ("2026-11-10 10:30" -> hour 20).
    date_match = _DATE_RE.search(lowered)
    day = None
    if date_match:
        try:
            day = date(int(date_match.group("y")),
                       int(date_match.group("m")),
                       int(date_match.group("d")))
        except ValueError:
            return None  # e.g. 2026-02-30 — not a real date
        lowered = lowered.replace(date_match.group(0), " ")

    time_match = _TIME_RE.search(lowered)
    if not time_match:
        return None
    hour = int(time_match.group("hour"))
    minute = int(time_match.group("minute") or 0)
    ampm = (time_match.group("ampm") or "").replace(".", "")
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None

    if day is not None:
        return datetime.combine(day, time(hour, minute), tzinfo=zone)

    target_date = now.date()
    if "tomorrow" in lowered:
        target_date = now.date() + timedelta(days=1)
    elif "today" not in lowered:
        for name, weekday in WEEKDAYS.items():
            if re.search(rf"\b{name}\b", lowered):
                delta = (weekday - now.weekday()) % 7
                if "next" in lowered:
                    delta += 7
                if delta == 0 and time(hour, minute) <= now.time():
                    delta = 7  # "monday" at 9am when it is already 10am
                target_date = now.date() + timedelta(days=delta)
                break

    candidate = datetime.combine(target_date, time(hour, minute), tzinfo=zone)
    if candidate <= now and "tomorrow" not in lowered \
            and not any(w in lowered for w in WEEKDAYS):
        # Bare time that already passed today -> tomorrow.
        candidate += timedelta(days=1)
    return candidate


def format_slot(slot: datetime, tz: ZoneInfo | str | None = None) -> str:
    """Human-readable slot, in the clinic timezone. A naive slot is
    read as clinic-local; an aware slot is converted."""
    zone = get_tz(tz) if isinstance(tz, str) else tz
    if zone is not None:
        shown = slot.astimezone(zone) if slot.tzinfo else slot.replace(tzinfo=zone)
    elif slot.tzinfo is None:
        shown = slot.replace(tzinfo=get_tz(DEFAULT_TZ_NAME))
    else:
        shown = slot
    return shown.strftime("%A, %d %B at %I:%M %p")
