"""Step 5: DLT compliance — sending window, DND/blocklist, template
registry (docs/compliance-dlt.md)."""

from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from receptionist import compliance
from receptionist.reminders import dispatch_reminder
from receptionist.sms import StubSmsSender
from receptionist.whatsapp import WhatsAppClient
from tests.test_whatsapp import FakeHttp, _appt, _client

IST = ZoneInfo("Asia/Kolkata")


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, 16, hour, minute, tzinfo=IST)  # a Monday


# -- sending window -------------------------------------------------------

@pytest.mark.parametrize("hour,expected", [
    (9, True), (12, True), (20, True),
    (8, False), (21, False), (2, False), (23, False),
])
def test_sending_window_0900_2100_ist(hour, expected):
    assert compliance.is_within_sending_window(_at(hour)) is expected


def test_sending_window_boundaries():
    assert compliance.is_within_sending_window(_at(9, 0)) is True
    assert compliance.is_within_sending_window(_at(8, 59)) is False
    assert compliance.is_within_sending_window(_at(20, 59)) is True
    assert compliance.is_within_sending_window(_at(21, 0)) is False


def test_sending_window_naive_datetime_read_as_ist():
    # A naive 02:00 must not be silently read as server-local time.
    naive = datetime(2026, 11, 16, 2, 0)
    assert compliance.is_within_sending_window(naive) is False
    assert compliance.is_within_sending_window(
        datetime(2026, 11, 16, 10, 0)) is True


def test_window_reason_names_window_and_time():
    reason = compliance.window_reason(_at(2, 30))
    assert "09:00" in reason and "21:00" in reason and "02:30" in reason


def test_retention_policy_defined():
    assert compliance.RETENTION_DAYS["call_transcripts"] == 90
    assert compliance.RETENTION_DAYS["billing_events"] == 2920
    assert compliance.RETENTION_DAYS["dnd_blocklist"] is None


# -- DND / blocklist ------------------------------------------------------

def test_blocked_number_never_messaged(store):
    appt = _appt(store)
    sms = StubSmsSender()
    store.block_phone("9876543210", "patient asked to stop")
    assert compliance.is_blocked(store, "9876543210") is True
    assert compliance.is_blocked(store, "9876543211") is False
    result = dispatch_reminder(store, appt, "Test Clinic", sms,
                               _client())
    assert result.channel == "blocked"
    assert result.ok is False
    assert sms.sent == []  # no channel was attempted
    assert store.get_appointment(appt.id).reminder_sent is False


def test_blocked_number_never_messaged_even_when_opted_in(store):
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    store.block_phone("9876543210", "DND")
    http = FakeHttp()
    result = dispatch_reminder(store, appt, "Test Clinic", StubSmsSender(),
                               _client(http))
    assert result.channel == "blocked"
    assert http.calls == []  # WhatsApp never attempted either


def test_unblocked_number_sends_normally(store):
    appt = _appt(store)
    sms = StubSmsSender()
    result = dispatch_reminder(store, appt, "Test Clinic", sms)
    assert result.channel == "sms"
    assert result.ok is True


# -- sending window deferral ----------------------------------------------

def test_out_of_window_reminder_deferred_not_sent(store):
    appt = _appt(store)
    sms = StubSmsSender()
    result = dispatch_reminder(
        store, appt, "Test Clinic", sms, enforce_window=True,
        now=_at(2, 0))
    assert result.channel == "deferred"
    assert result.ok is False
    assert "09:00" in result.error
    assert sms.sent == []
    assert store.get_appointment(appt.id).reminder_sent is False


def test_in_window_reminder_sends_when_enforced(store):
    appt = _appt(store)
    sms = StubSmsSender()
    result = dispatch_reminder(
        store, appt, "Test Clinic", sms, enforce_window=True,
        now=_at(10, 0))
    assert result.channel == "sms"
    assert result.ok is True


def test_window_off_by_default_sends_at_night(store):
    # Transactional reminders are exempt from the promo window, so
    # the default (enforce_window=False) still sends at 02:00.
    appt = _appt(store)
    sms = StubSmsSender()
    result = dispatch_reminder(store, appt, "Test Clinic", sms,
                               now=_at(2, 0))
    assert result.channel == "sms"
    assert result.ok is True


# -- template registry -----------------------------------------------------

def test_builtin_template_approved_by_default_on_sqlite_demo(store):
    # DV-52/DV-55: the SQLite demo store has no durable registry, so
    # the built-in appointment_reminder template counts as approved
    # without registration; any other name does not. (Postgres stays
    # fail-closed — no row means not approved.)
    assert compliance.is_template_approved(store,
                                           "appointment_reminder") is True
    assert compliance.is_template_approved(store, "promo_offer") is False
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    result = dispatch_reminder(store, appt, "Test Clinic", StubSmsSender(),
                               _client())
    assert result.channel == "whatsapp"


def test_unapproved_template_never_sent_falls_back_to_sms(store):
    # SQLite demo store: only the built-in template counts as
    # approved, so a differently-named template is never attempted.
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    sms = StubSmsSender()
    http = FakeHttp()
    client = WhatsAppClient("pnid_test123", "tok_test",
                            template_name="promo_offer",
                            http_client=http)
    result = dispatch_reminder(store, appt, "Test Clinic", sms, client)
    assert result.channel == "sms"
    assert http.calls == []  # the unapproved template was never sent
    assert store.get_appointment(appt.id).reminder_sent is True


def test_approved_template_sent_on_sqlite(store):
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    store.register_template("appointment_reminder", "utility", "approved")
    assert compliance.is_template_approved(store,
                                           "appointment_reminder") is True
    result = dispatch_reminder(store, appt, "Test Clinic", StubSmsSender(),
                               _client())
    assert result.channel == "whatsapp"


def test_template_rejected_after_approval_blocks_sends(store):
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    store.register_template("appointment_reminder", "utility", "approved")
    store.register_template("appointment_reminder", "utility", "rejected")
    assert compliance.is_template_approved(store,
                                           "appointment_reminder") is False
    sms = StubSmsSender()
    http = FakeHttp()
    result = dispatch_reminder(store, appt, "Test Clinic", sms,
                               _client(http))
    assert result.channel == "sms"
    assert http.calls == []


def test_can_message_gate():
    from receptionist.db import Store as _Store  # noqa: F401 - documents the store contract

    class _FakeStore:
        def __init__(self):
            self.blocked = set()
            self.templates = {}

        def is_phone_blocked(self, phone):
            return phone in self.blocked

        def get_template_status(self, name):
            return self.templates.get(name)

    store = _FakeStore()
    assert compliance.can_message(store, "9876543210",
                                  "appointment_reminder") == (
        False, "template 'appointment_reminder' is not approved")
    store.templates["appointment_reminder"] = "approved"
    assert compliance.can_message(store, "9876543210",
                                  "appointment_reminder")[0] is True
    store.blocked.add("9876543210")
    allowed, reason = compliance.can_message(
        store, "9876543210", "appointment_reminder")
    assert allowed is False and "blocklist" in reason


# -- DV-26: no raw phone in call logs --------------------------------------

def test_call_started_logs_masked_phone_not_raw(receptionist, caplog):
    """DV-26: the call_started (and call_finished) log lines must
    never contain the raw caller phone — only the masked form."""
    phone = "9876543210"
    receptionist.caller_phone = phone
    receptionist.phone = phone
    with caplog.at_level(logging.INFO, logger="receptionist.conversation"):
        receptionist.start()
        receptionist.finish()
    text = caplog.text
    assert phone not in text
    assert "******3210" in text


def test_call_started_unknown_caller_logs_no_phone(receptionist, caplog):
    receptionist.caller_phone = ""
    with caplog.at_level(logging.INFO, logger="receptionist.conversation"):
        receptionist.start()
    assert "9876543210" not in caplog.text
