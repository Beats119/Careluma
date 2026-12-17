"""Booking rules: conflicts, cancellation, rescheduling."""

from __future__ import annotations

from datetime import timedelta

import pytest

from receptionist.db import ConflictError
from tests.conftest import book, next_working_day


def test_booking_creates_appointment(store):
    slot = next_working_day()
    appt = book(store, "Dr. Ananya Rao", slot)
    assert appt.id is not None
    assert appt.status == "booked"
    assert appt.start == slot
    assert appt.end == slot + timedelta(minutes=30)


def test_same_doctor_overlap_conflicts(store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot)
    with pytest.raises(ConflictError):
        book(store, "Dr. Ananya Rao", slot + timedelta(minutes=15))


def test_same_doctor_adjacent_slot_is_fine(store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot)
    # Back-to-back: 10:30-11:00 then 11:00-11:30 must not conflict.
    appt = book(store, "Dr. Ananya Rao", slot + timedelta(minutes=30))
    assert appt.status == "booked"


def test_different_doctor_same_time_is_fine(store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot)
    appt = book(store, "Dr. Vikram Shah", slot)
    assert appt.status == "booked"


def test_cancel_frees_the_slot(store):
    slot = next_working_day()
    appt = book(store, "Dr. Ananya Rao", slot)
    cancelled = store.cancel_appointment(appt.id)
    assert cancelled is not None and cancelled.status == "cancelled"
    # The same slot can now be booked again.
    again = book(store, "Dr. Ananya Rao", slot, name="Second Patient")
    assert again.status == "booked"


def test_cancel_unknown_id_returns_none(store):
    assert store.cancel_appointment(9999) is None


def test_reschedule_moves_appointment(store):
    slot = next_working_day()
    appt = book(store, "Dr. Ananya Rao", slot)
    new_start = slot + timedelta(days=1)
    moved = store.reschedule_appointment(
        appt.id, new_start, new_start + timedelta(minutes=30))
    assert moved.start == new_start
    # Old slot is free again.
    book(store, "Dr. Ananya Rao", slot, name="Second Patient")


def test_reschedule_into_taken_slot_conflicts(store):
    slot = next_working_day()
    first = book(store, "Dr. Ananya Rao", slot)
    book(store, "Dr. Ananya Rao", slot + timedelta(hours=1))
    with pytest.raises(ConflictError):
        store.reschedule_appointment(
            first.id, slot + timedelta(hours=1),
            slot + timedelta(hours=1, minutes=30))


def test_reschedule_cancelled_appointment_fails(store):
    slot = next_working_day()
    appt = book(store, "Dr. Ananya Rao", slot)
    store.cancel_appointment(appt.id)
    with pytest.raises(ValueError):
        store.reschedule_appointment(
            appt.id, slot + timedelta(days=1),
            slot + timedelta(days=1, minutes=30))
