"""Reminder job: only due, booked, un-reminded appointments."""

from __future__ import annotations

from datetime import datetime, timedelta

from receptionist.reminders import due_reminders, send_due_reminders
from receptionist.sms import StubSmsSender
from tests.conftest import book, next_working_day


def test_due_reminder_found(store):
    slot = next_working_day()
    appt = book(store, "Dr. Ananya Rao", slot)
    now = slot - timedelta(hours=12)  # 12h before, inside the 24h window
    due = due_reminders(store, lead_hours=24, now=now)
    assert [a.id for a in due] == [appt.id]


def test_far_future_appointment_not_due(store):
    slot = next_working_day(days_ahead=5)
    book(store, "Dr. Ananya Rao", slot)
    due = due_reminders(store, lead_hours=24, now=datetime.now())
    assert due == []


def test_cancelled_appointment_not_reminded(store):
    slot = next_working_day()
    appt = book(store, "Dr. Ananya Rao", slot)
    store.cancel_appointment(appt.id)
    due = due_reminders(store, lead_hours=24,
                        now=slot - timedelta(hours=12))
    assert due == []


def test_sending_marks_reminder_sent_once(store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot)
    sender = StubSmsSender()
    now = slot - timedelta(hours=12)
    sent = send_due_reminders(store, sender, "Test Clinic",
                              lead_hours=24, now=now)
    assert len(sent) == 1
    assert len(sender.sent) == 1
    assert "Test Clinic" in sender.sent[0]["message"]
    assert "9876543210" == sender.sent[0]["phone"]
    # Second run: nothing left to send.
    sent_again = send_due_reminders(store, sender, "Test Clinic",
                                    lead_hours=24, now=now)
    assert sent_again == []
    assert len(sender.sent) == 1


def test_dry_run_does_not_mark_sent(store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot)
    sender = StubSmsSender()
    now = slot - timedelta(hours=12)
    due = send_due_reminders(store, sender, "Test Clinic",
                             lead_hours=24, now=now, dry_run=True)
    assert len(due) == 1
    assert sender.sent == []
    assert store.get_appointment(due[0].id).reminder_sent is False
