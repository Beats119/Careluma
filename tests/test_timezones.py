"""Timezone behavior: everything is stored as UTC in the DB and
displayed in the clinic's local timezone (Asia/Kolkata by default).

These tests were written FIRST (TDD) and failed against the v0.1
code, which used naive datetimes everywhere.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from receptionist.config import ClinicConfig, Settings
from receptionist.db import ConflictError, Store
from receptionist.slots import (
    available_slots,
    format_slot,
    next_available,
    parse_preferred_time,
    slots_for_day,
)
from receptionist.timeutil import (
    DEFAULT_TZ_NAME,
    ensure_aware,
    get_tz,
    to_local,
    to_utc,
)

KOLKATA = ZoneInfo("Asia/Kolkata")


# -- timeutil helpers -------------------------------------------------

def test_get_tz_valid():
    assert get_tz("Asia/Kolkata") == KOLKATA
    assert get_tz("UTC") == ZoneInfo("UTC")


def test_get_tz_invalid_names_the_value():
    with pytest.raises(ValueError, match="Mars/Olympus"):
        get_tz("Mars/Olympus")
    with pytest.raises(ValueError, match="Not/AZone"):
        get_tz("Not/AZone")


def test_to_utc_converts_local_to_utc():
    local = datetime(2026, 11, 10, 10, 30, tzinfo=KOLKATA)
    utc = to_utc(local)
    assert utc.tzinfo == UTC
    assert (utc.hour, utc.minute) == (5, 0)  # +05:30 ahead of UTC


def test_to_utc_assumes_clinic_tz_for_naive():
    naive = datetime(2026, 11, 10, 10, 30)
    assert to_utc(naive).isoformat() == "2026-11-10T05:00:00+00:00"


def test_to_local_converts_back():
    utc = datetime(2026, 11, 10, 5, 0, tzinfo=UTC)
    assert to_local(utc, KOLKATA).strftime("%H:%M") == "10:30"


def test_ensure_aware_keeps_aware_and_localises_naive():
    aware = datetime(2026, 11, 10, 5, 0, tzinfo=UTC)
    assert ensure_aware(aware, KOLKATA) == aware
    naive = datetime(2026, 11, 10, 10, 30)
    assert ensure_aware(naive, KOLKATA) == naive.replace(tzinfo=KOLKATA)


def test_default_timezone_is_kolkata():
    assert DEFAULT_TZ_NAME == "Asia/Kolkata"


# -- config ------------------------------------------------------------

def test_clinic_config_default_timezone(clinic):
    assert clinic.timezone == "Asia/Kolkata"


def test_clinic_config_rejects_bad_timezone():
    with pytest.raises(ValueError, match="clinic.timezone"):
        ClinicConfig(timezone="Mars/Olympus")


def test_settings_load_rejects_bad_timezone(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("clinic:\n  timezone: 'Not/AZone'\n")
    with pytest.raises(ValueError, match="clinic.timezone"):
        Settings.load(bad)


def test_settings_load_rejects_bad_work_hours(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("clinic:\n  work_start: '25:00'\n")
    with pytest.raises(ValueError, match="clinic.work_start"):
        Settings.load(bad)


def test_settings_load_rejects_end_before_start(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("clinic:\n  work_start: '19:00'\n  work_end: '09:00'\n")
    with pytest.raises(ValueError, match="clinic.work_start"):
        Settings.load(bad)


def test_settings_load_rejects_bad_slot_minutes(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("clinic:\n  slot_minutes: 0\n")
    with pytest.raises(ValueError, match="clinic.slot_minutes"):
        Settings.load(bad)


def test_settings_load_rejects_bad_working_days(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("clinic:\n  working_days: [0, 8]\n")
    with pytest.raises(ValueError, match="clinic.working_days"):
        Settings.load(bad)


def test_settings_load_rejects_no_doctors(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("clinic:\n  doctors: []\n")
    with pytest.raises(ValueError, match="clinic.doctors"):
        Settings.load(bad)


def test_settings_load_rejects_bad_llm_provider(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("clinic:\n  doctors:\n    - name: 'Dr. A'\n      specialty: 'GP'\n"
                   "llm:\n  provider: 'gpt-5'\n")
    with pytest.raises(ValueError, match="llm.provider"):
        Settings.load(bad)


# -- slots -------------------------------------------------------------

def test_slots_for_day_are_timezone_aware(clinic):
    day = datetime(2026, 11, 10).date()  # a Tuesday
    slots = slots_for_day(clinic, day)
    assert slots, "expected slots on a working day"
    assert all(s.tzinfo is not None for s in slots)
    assert slots[0].tzinfo == KOLKATA
    assert slots[0].strftime("%H:%M") == "09:00"


def test_parse_preferred_time_is_timezone_aware(clinic):
    now = datetime(2026, 11, 9, 8, 0, tzinfo=KOLKATA)  # Monday 8am
    parsed = parse_preferred_time("tomorrow 10:30", now=now, tz=KOLKATA)
    assert parsed is not None
    assert parsed.tzinfo == KOLKATA
    assert (parsed.day, parsed.hour, parsed.minute) == (10, 10, 30)


def test_parse_preferred_time_with_utc_now(clinic):
    # `now` in UTC must still resolve "tomorrow" in clinic time.
    now = datetime(2026, 11, 9, 2, 30, tzinfo=UTC)  # 08:00 in Kolkata
    parsed = parse_preferred_time("tomorrow 10:30", now=now, tz=KOLKATA)
    assert parsed is not None and parsed.day == 10


def test_format_slot_shows_local_time_for_utc_instant():
    utc = datetime(2026, 11, 10, 5, 0, tzinfo=UTC)
    assert "10:30 AM" in format_slot(utc, tz=KOLKATA)


def test_next_available_is_timezone_aware(clinic, store):
    now = datetime(2026, 11, 9, 8, 0, tzinfo=KOLKATA)
    slots = next_available(clinic, store, "Dr. Ananya Rao", start_from=now)
    assert slots
    assert all(s.tzinfo is not None for s in slots)


def test_available_slots_respects_closed_day(clinic, store):
    sunday = datetime(2026, 11, 15).date()  # a Sunday
    assert available_slots(clinic, store, sunday, "Dr. Ananya Rao") == []


# -- store: UTC on disk, local in memory -------------------------------

def test_store_writes_utc_and_reads_local(tmp_path):
    store = Store(tmp_path / "tz.db", tz="Asia/Kolkata")
    local = datetime(2026, 11, 10, 10, 30, tzinfo=KOLKATA)
    appt = store.create_appointment(
        "Riya", "9876543210", "Dr. Ananya Rao", "Checkup",
        local, local + timedelta(minutes=30))
    # Raw value on disk must be UTC.
    raw = sqlite3.connect(tmp_path / "tz.db").execute(
        "SELECT start FROM appointments WHERE id = ?", (appt.id,)
    ).fetchone()[0]
    assert raw == "2026-11-10T05:00:00+00:00", raw
    # What the app sees is the local time again.
    assert appt.start.tzinfo == KOLKATA
    assert (appt.start.hour, appt.start.minute) == (10, 30)
    again = store.get_appointment(appt.id)
    assert again is not None and again.start == local


def test_store_accepts_naive_datetimes_as_clinic_local(tmp_path):
    store = Store(tmp_path / "tz.db", tz="Asia/Kolkata")
    naive = datetime(2026, 11, 10, 10, 30)
    appt = store.create_appointment(
        "Riya", "9876543210", "Dr. Ananya Rao", "Checkup",
        naive, naive + timedelta(minutes=30))
    assert appt.start == naive.replace(tzinfo=KOLKATA)


def test_store_rejects_bad_timezone():
    with pytest.raises(ValueError, match="Asia/Kolkata|timezone"):
        Store(":memory:", tz="Not/AZone")


def test_overlap_check_is_timezone_safe(tmp_path):
    # Same instant written once as +05:30 and once as UTC must conflict.
    store = Store(tmp_path / "tz.db", tz="Asia/Kolkata")
    local = datetime(2026, 11, 10, 10, 30, tzinfo=KOLKATA)
    store.create_appointment("A", "1111111111", "Dr. Ananya Rao", "X",
                             local, local + timedelta(minutes=30))
    utc_same = datetime(2026, 11, 10, 5, 0, tzinfo=UTC)
    with pytest.raises(ConflictError):
        store.create_appointment("B", "2222222222", "Dr. Ananya Rao", "X",
                                 utc_same, utc_same + timedelta(minutes=30))
