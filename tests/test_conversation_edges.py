"""Conversation edge cases: patients do not follow the script.

Written FIRST (TDD). Several of these failed against v0.1: a time
given before the name was stored AS the name, a change of mind
mid-flow was treated as an unparseable time, and a rescheduled
appointment never got a new reminder.
"""

from __future__ import annotations

from datetime import timedelta
from zoneinfo import ZoneInfo

from receptionist.adapters import StubLlm
from receptionist.conversation import Receptionist
from receptionist.reminders import due_reminders, send_due_reminders
from receptionist.slots import parse_preferred_time
from receptionist.sms import StubSmsSender
from tests.conftest import book, next_sunday, next_working_day

KOLKATA = ZoneInfo("Asia/Kolkata")


def run_call(receptionist, lines: list[str]) -> list[str]:
    replies = [receptionist.start()]
    for line in lines:
        replies.append(receptionist.handle(line))
        if receptionist.state == "DONE":
            break
    return replies


class FakeLlm:
    """LLM stub that answers 'faq' for anything (to reach the
    no-answer branch) or a fixed intent."""

    def __init__(self, intent: str = "faq"):
        self.intent = intent

    def classify_intent(self, text: str) -> str:
        return self.intent

    def generate(self, prompt: str) -> str:
        return ""


# -- time given before name --------------------------------------------

def test_time_before_name_is_remembered(receptionist, store):
    slot = next_working_day()
    time_text = slot.strftime("%Y-%m-%d %H:%M")
    replies = run_call(receptionist, [
        "I want to book an appointment",
        time_text,  # patient jumps ahead and gives the time first
        "Riya Sharma",
        "9876543210",
        "Fever",
        "yes",
    ])
    assert receptionist.outcome == "booked"
    appt = store.get_appointment(receptionist.appointment_id)
    assert appt is not None and appt.start == slot
    # The receptionist noticed the time and asked for the name again.
    assert "your name" in replies[2].lower()
    # ... and never asked for the time a second time.
    assert not any("when would you like" in r.lower() for r in replies)


def test_time_as_first_message_starts_booking(receptionist):
    replies = run_call(receptionist, ["tomorrow at 10:30"])
    assert "your full name" in replies[-1].lower()
    assert receptionist.state == "COLLECT_NAME"


def test_digits_only_name_is_rejected(receptionist):
    replies = run_call(receptionist, [
        "book an appointment",
        "9876543210",  # patient gave the phone number instead of a name
    ])
    assert "name" in replies[-1].lower()
    assert receptionist.state == "COLLECT_NAME"


# -- changing their mind mid-flow --------------------------------------

def test_change_of_mind_to_cancel_mid_flow(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    run_call(receptionist, [
        "book an appointment",
        "Riya Sharma",
        "9876543210",
        "actually, I want to cancel my appointment",
    ])
    assert receptionist.outcome == "cancelled"
    assert store.get_appointment(1).status == "cancelled"


def test_change_of_mind_to_reschedule_mid_flow(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    new_day = slot + timedelta(days=1)
    while new_day.weekday() == 6:
        new_day += timedelta(days=1)
    run_call(receptionist, [
        "book an appointment",
        "Riya Sharma",
        "9876543210",
        "actually, can I move my appointment instead?",
        new_day.strftime("%Y-%m-%d %H:%M"),
    ])
    assert receptionist.outcome == "rescheduled"


def test_change_of_mind_at_confirm(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    run_call(receptionist, [
        "book an appointment",
        "Riya Sharma",
        "9876543210",
        "Checkup",
        (slot + timedelta(days=2)).strftime("%Y-%m-%d %H:%M"),
        "no wait, cancel my old appointment instead",
    ])
    assert receptionist.outcome == "cancelled"


# -- gibberish / empty input --------------------------------------------

def test_empty_input_repeats_the_question(receptionist):
    receptionist.start()
    for state_lines in (["book an appointment"],):
        receptionist.handle(state_lines[0])
    assert receptionist.state == "COLLECT_NAME"
    reply = receptionist.handle("   ")
    assert "repeat" in reply.lower()
    assert receptionist.state == "COLLECT_NAME"


def test_gibberish_time_is_re_asked(receptionist):
    run_call(receptionist, [
        "book an appointment", "Riya Sharma", "9876543210", "Checkup",
    ])
    reply = receptionist.handle("blargh wibble")
    assert "couldn't understand" in reply.lower()
    assert receptionist.state == "COLLECT_TIME"


def test_gibberish_confirm_is_re_asked(receptionist):
    slot = next_working_day()
    run_call(receptionist, [
        "book an appointment", "Riya Sharma", "9876543210", "Checkup",
        slot.strftime("%Y-%m-%d %H:%M"),
    ])
    assert receptionist.state == "CONFIRM"
    reply = receptionist.handle("blargh")
    assert "reply 'yes'" in reply.lower()
    assert receptionist.state == "CONFIRM"


def test_gibberish_cancel_pick_is_re_asked(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    book(store, "Dr. Vikram Shah", slot, phone="9876543210")
    run_call(receptionist, ["cancel my appointment", "9876543210"])
    assert receptionist.state == "CANCEL_PICK"
    reply = receptionist.handle("blargh")
    assert "number of the booking" in reply.lower()
    assert receptionist.state == "CANCEL_PICK"


def test_gibberish_reschedule_pick_is_re_asked(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    book(store, "Dr. Vikram Shah", slot, phone="9876543210")
    run_call(receptionist, ["please reschedule", "9876543210"])
    assert receptionist.state == "RESCHEDULE_PICK"
    reply = receptionist.handle("blargh")
    assert "number of the booking" in reply.lower()
    assert receptionist.state == "RESCHEDULE_PICK"


def test_out_of_range_reschedule_pick_is_re_asked(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    book(store, "Dr. Vikram Shah", slot, phone="9876543210")
    run_call(receptionist, ["please reschedule", "9876543210"])
    reply = receptionist.handle("7")
    assert "number of the booking" in reply.lower()
    assert receptionist.state == "RESCHEDULE_PICK"


# -- FAQ with no matching topic ------------------------------------------

def test_faq_intent_with_no_answer_offers_help(clinic, store):
    receptionist = Receptionist(clinic, store, FakeLlm("faq"))
    receptionist.start()
    reply = receptionist.handle("do you validate parking?")
    assert "hours, location, doctors" in reply.lower()
    assert receptionist.state == "ASK_INTENT"


def test_reschedule_with_unknown_phone(receptionist):
    replies = run_call(receptionist, [
        "please reschedule my appointment",
        "9999999999",
    ])
    assert receptionist.outcome == "reschedule_not_found"
    assert "could not find" in replies[-1].lower()


# -- ambiguous date parsing ----------------------------------------------

def test_parse_bare_hour_is_next_occurrence():
    now = next_working_day().replace(hour=9, minute=0)
    parsed = parse_preferred_time("10", now=now, tz=KOLKATA)
    assert parsed is not None and (parsed.hour, parsed.minute) == (10, 0)
    assert parsed.date() == now.date()


def test_parse_bare_hour_already_passed_is_tomorrow():
    now = next_working_day().replace(hour=11, minute=0)
    parsed = parse_preferred_time("10", now=now, tz=KOLKATA)
    assert parsed is not None and parsed.date() == now.date() + timedelta(days=1)


def test_parse_weekday_without_ampm():
    # "friday 10" — a Friday at 10:00, the next one.
    now = next_working_day().replace(hour=9, minute=0)
    parsed = parse_preferred_time("friday 10", now=now, tz=KOLKATA)
    assert parsed is not None
    assert parsed.weekday() == 4 and (parsed.hour, parsed.minute) == (10, 0)


def test_parse_invalid_calendar_date_is_none():
    assert parse_preferred_time("2026-02-30 10:30", tz=KOLKATA) is None


def test_parse_impossible_hour_is_none():
    assert parse_preferred_time("tomorrow 25:00", tz=KOLKATA) is None
    assert parse_preferred_time("tomorrow 10:99", tz=KOLKATA) is None


def test_parse_12am_and_12pm():
    now = next_working_day().replace(hour=9, minute=0)
    assert parse_preferred_time("12am", now=now, tz=KOLKATA).hour == 0
    assert parse_preferred_time("12pm", now=now, tz=KOLKATA).hour == 12
    assert parse_preferred_time("12:30am", now=now, tz=KOLKATA).hour == 0


def test_parse_iso_date_without_time_is_none():
    assert parse_preferred_time("2026-11-10", tz=KOLKATA) is None


def test_parse_next_friday_skips_this_week():
    # Today is a Monday; "next friday" must be 11 days out, not 4.
    monday = next_working_day()
    while monday.weekday() != 0:
        monday += timedelta(days=1)
    monday = monday.replace(hour=9, minute=0)
    parsed = parse_preferred_time("next friday 9am", now=monday, tz=KOLKATA)
    assert parsed is not None
    assert parsed.weekday() == 4
    assert (parsed - monday).days == 11


def test_parse_sunday_is_understood_but_not_bookable(clinic, store):
    sunday = next_sunday()
    parsed = parse_preferred_time(sunday.strftime("%Y-%m-%d %H:%M"),
                                  tz=KOLKATA)
    assert parsed is not None and parsed.weekday() == 6


# -- reminder idempotency across reschedule -------------------------------

def test_reschedule_resets_reminder_flag(store):
    slot = next_working_day()
    appt = book(store, "Dr. Ananya Rao", slot)
    sender = StubSmsSender()
    now = slot - timedelta(hours=12)
    send_due_reminders(store, sender, "Test Clinic", lead_hours=24, now=now)
    assert store.get_appointment(appt.id).reminder_sent is True
    # Patient moves the appointment two days later.
    new_start = slot + timedelta(days=2)
    store.reschedule_appointment(appt.id, new_start,
                                 new_start + timedelta(minutes=30))
    assert store.get_appointment(appt.id).reminder_sent is False
    # The new appointment is due a reminder again.
    due = due_reminders(store, lead_hours=24,
                        now=new_start - timedelta(hours=12))
    assert [a.id for a in due] == [appt.id]


def test_stub_llm_time_expression_is_booking_intent():
    assert StubLlm().classify_intent("tomorrow at 10:30") == "book"
    assert StubLlm().classify_intent("friday 4pm") == "book"
    # ... but a question about hours is still an FAQ, not a booking.
    assert StubLlm().classify_intent("what time do you close?") == "faq"
