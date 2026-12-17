"""End-to-end conversation flows, driven exactly like a patient call."""

from __future__ import annotations

from datetime import timedelta

from tests.conftest import book, next_working_day


def run_call(receptionist, lines: list[str]) -> list[str]:
    replies = [receptionist.start()]
    for line in lines:
        replies.append(receptionist.handle(line))
        if receptionist.state == "DONE":
            break
    return replies


def test_full_booking_flow(receptionist, store):
    slot = next_working_day()
    time_text = slot.strftime("%Y-%m-%d %H:%M")
    replies = run_call(receptionist, [
        "I want to book an appointment",
        "Riya Sharma",
        "9876543210",
        "Fever and cough",
        time_text,
        "yes",
    ])
    assert receptionist.outcome == "booked"
    assert receptionist.appointment_id is not None
    appt = store.get_appointment(receptionist.appointment_id)
    assert appt is not None
    assert appt.patient_name == "Riya Sharma"
    assert appt.phone == "9876543210"
    assert appt.start == slot
    assert "confirmed" in replies[-1].lower()
    # The call is logged for the clinic to audit.
    receptionist.finish()
    assert len(store.list_call_logs()) == 1
    assert store.list_call_logs()[0]["outcome"] == "booked"


def test_booking_conflict_offers_alternatives(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot)  # someone else took the slot
    time_text = slot.strftime("%Y-%m-%d %H:%M")
    replies = run_call(receptionist, [
        "book an appointment",
        "Riya Sharma",
        "9876543210",
        "Checkup",
        time_text,
        "1",
    ])
    assert receptionist.outcome == "booked"
    appt = store.get_appointment(receptionist.appointment_id)
    assert appt is not None and appt.start != slot
    assert "these times" in replies[-2].lower()
    receptionist.finish()


def test_sunday_booking_is_redirected(receptionist, store):
    # Find the next Sunday and try to book it.
    day = next_working_day()
    while day.weekday() != 6:
        day += timedelta(days=1)
    sunday = day.replace(hour=10, minute=30)
    replies = run_call(receptionist, [
        "book an appointment",
        "Riya Sharma",
        "9876543210",
        "Checkup",
        sunday.strftime("%Y-%m-%d %H:%M"),
        "1",
    ])
    assert receptionist.outcome == "booked"
    appt = store.get_appointment(receptionist.appointment_id)
    assert appt is not None and appt.start.weekday() != 6
    assert "closed" in replies[-2].lower()
    receptionist.finish()


def test_faq_branch_answers_and_continues(receptionist):
    replies = run_call(receptionist, ["What time do you close?"])
    assert "Monday to Saturday" in replies[-1]
    assert receptionist.state == "ASK_INTENT"  # still on the call
    assert receptionist.outcome == "faq_answered"


def test_cancel_flow_by_phone(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    replies = run_call(receptionist, [
        "I need to cancel my appointment",
        "9876543210",
    ])
    assert receptionist.outcome == "cancelled"
    assert store.get_appointment(1).status == "cancelled"
    assert "cancelled" in replies[-1].lower()
    receptionist.finish()


def test_cancel_with_no_booking(receptionist):
    replies = run_call(receptionist, [
        "cancel my appointment",
        "9999999999",
    ])
    assert receptionist.outcome == "cancel_not_found"
    assert "could not find" in replies[-1].lower()
    receptionist.finish()


def test_reschedule_flow(receptionist, store):
    slot = next_working_day()
    appt = book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    new_day = slot + timedelta(days=1)
    while new_day.weekday() == 6:  # skip Sunday — clinic closed
        new_day += timedelta(days=1)
    new_time = new_day.strftime("%Y-%m-%d %H:%M")
    replies = run_call(receptionist, [
        "please reschedule my appointment",
        "9876543210",
        new_time,
    ])
    assert receptionist.outcome == "rescheduled"
    moved = store.get_appointment(appt.id)
    assert moved is not None
    assert moved.start == new_day
    assert "moved to" in replies[-1].lower()
    receptionist.finish()


def test_unknown_input_does_not_guess(receptionist):
    replies = run_call(receptionist, ["blargh wibble zorp"])
    assert "did not understand" in replies[-1].lower()
    assert receptionist.state == "ASK_INTENT"


def test_short_phone_number_is_rejected(receptionist):
    replies = run_call(receptionist, [
        "book an appointment",
        "Riya Sharma",
        "123",
    ])
    assert "too short" in replies[-1].lower()
    assert receptionist.state == "COLLECT_PHONE"
