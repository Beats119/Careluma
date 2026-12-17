"""Gap-closing tests: every branch the coverage report still flags.

These are the awkward corners — a slot taken between offer and
confirm, a fully-booked week, a legacy database row, a call that
reaches DONE and keeps talking. Each one pins a real behaviour.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]

from receptionist.adapters import StubLlm
from receptionist.app import create_app
from receptionist.config import ClinicConfig, Doctor, Settings
from receptionist.conversation import Receptionist
from receptionist.db import Store
from receptionist.demo import build_scripted_calls
from receptionist.demo import main as demo_main
from receptionist.slots import (
    format_slot,
    next_available,
    parse_preferred_time,
    slots_for_day,
)
from receptionist.timeutil import now_in
from tests.conftest import authed_client, book, next_working_day

KOLKATA = ZoneInfo("Asia/Kolkata")


def run_call(receptionist, lines: list[str]) -> list[str]:
    replies = [receptionist.start()]
    for line in lines:
        replies.append(receptionist.handle(line))
        if receptionist.state == "DONE":
            break
    return replies


def _monday_only_clinic() -> ClinicConfig:
    return ClinicConfig(
        name="Test Clinic", phone="+91 90000 00000", address="1 Test Road",
        hours="Mondays only", consultation_fee="Rs. 500",
        doctors=[Doctor(name="Dr. Ananya Rao", specialty="General Physician")],
        services=["General consultation"], slot_minutes=30,
        work_start="09:00", work_end="19:00", working_days=[0],
        timezone="Asia/Kolkata")


def _next_monday() -> datetime:
    """The next Monday strictly in the future, at 10:30."""
    day = now_in(KOLKATA) + timedelta(days=1)
    while day.weekday() != 0:
        day += timedelta(days=1)
    return day.replace(hour=10, minute=30, second=0, microsecond=0)


def _book_all_monday_slots(store: Store, monday: datetime) -> None:
    for slot in slots_for_day(_monday_only_clinic(), monday.date()):
        book(store, "Dr. Ananya Rao", slot)


def _write_config(tmp_path, db_name="gaps.db"):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(f"""
clinic:
  name: "Test Clinic"
  phone: "+91 90000 00000"
  address: "1 Test Road"
  hours: "Mon-Sat 9-7"
  consultation_fee: "Rs. 500"
  doctors:
    - name: "Dr. Ananya Rao"
      specialty: "General Physician"
  services: ["General consultation"]
  slot_minutes: 30
  work_start: "09:00"
  work_end: "19:00"
  working_days: [0, 1, 2, 3, 4, 5]
  timezone: "Asia/Kolkata"
llm:
  provider: "stub"
reminders:
  lead_hours: 24
database:
  path: "{tmp_path / db_name}"
""")
    return cfg


# -- conversation: remaining branches ------------------------------------

def test_handle_after_done_is_polite(receptionist, store):
    slot = next_working_day()
    run_call(receptionist, [
        "book an appointment", "Riya Sharma", "9876543210", "Checkup",
        slot.strftime("%Y-%m-%d %H:%M"), "yes",
    ])
    assert receptionist.state == "DONE"
    reply = receptionist.handle("hello again")
    assert "anything else" in reply.lower()


def test_caller_phone_known_skips_phone_step(clinic, store):
    receptionist = Receptionist(clinic, store, StubLlm(),
                                caller_phone="9876543210")
    replies = run_call(receptionist, ["book an appointment", "Riya Sharma"])
    assert receptionist.state == "COLLECT_REASON"
    assert "reason for your visit" in replies[-1].lower()


def test_reason_naming_a_doctor_switches_doctor(receptionist):
    slot = next_working_day()
    replies = run_call(receptionist, [
        "book an appointment", "Riya Sharma", "9876543210",
        "My child needs to see Dr. Vikram Shah",
        slot.strftime("%Y-%m-%d %H:%M"),
    ])
    assert "Dr. Vikram Shah" in replies[-1]
    assert receptionist.doctor == "Dr. Vikram Shah"


def test_past_time_at_collect_time_is_rejected(receptionist):
    run_call(receptionist, [
        "book an appointment", "Riya Sharma", "9876543210", "Checkup",
    ])
    past = (now_in(KOLKATA) - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")
    reply = receptionist.handle(past)
    assert "in the past" in reply.lower()
    assert receptionist.state == "COLLECT_TIME"


def test_confirm_no_declines_booking(receptionist):
    slot = next_working_day()
    run_call(receptionist, [
        "book an appointment", "Riya Sharma", "9876543210", "Checkup",
        slot.strftime("%Y-%m-%d %H:%M"),
    ])
    assert receptionist.state == "CONFIRM"
    reply = receptionist.handle("no")
    assert receptionist.outcome == "booking_declined"
    assert "not booked anything" in reply.lower()


def test_slot_taken_between_offer_and_confirm(receptionist, store):
    slot = next_working_day()
    run_call(receptionist, [
        "book an appointment", "Riya Sharma", "9876543210", "Checkup",
        slot.strftime("%Y-%m-%d %H:%M"),
    ])
    assert receptionist.state == "CONFIRM"
    # Another patient takes the exact slot before Riya confirms.
    book(store, "Dr. Ananya Rao", slot, name="Other Patient",
         phone="9000000002")
    reply = receptionist.handle("1")
    assert "just taken" in reply.lower()
    assert receptionist.state == "COLLECT_TIME"


def test_closed_day_with_no_slots_all_week(clinic, store):
    monday_clinic = _monday_only_clinic()
    receptionist = Receptionist(monday_clinic, store, StubLlm())
    monday = _next_monday()
    _book_all_monday_slots(store, monday)
    sunday = monday - timedelta(days=1)
    replies = run_call(receptionist, [
        "book an appointment", "Riya Sharma", "9876543210", "Checkup",
        sunday.strftime("%Y-%m-%d %H:%M"),
    ])
    assert "could not find a free slot" in replies[-1].lower()


def test_no_free_slots_around_wanted_time(clinic, store):
    monday_clinic = _monday_only_clinic()
    receptionist = Receptionist(monday_clinic, store, StubLlm())
    monday = _next_monday()
    _book_all_monday_slots(store, monday)
    replies = run_call(receptionist, [
        "book an appointment", "Riya Sharma", "9876543210", "Checkup",
        monday.strftime("%Y-%m-%d %H:%M"),
    ])
    assert "no free slot around" in replies[-1].lower()
    assert receptionist.state == "COLLECT_TIME"


def test_cancel_pick_by_number(receptionist, store):
    slot = next_working_day()
    first = book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    book(store, "Dr. Vikram Shah", slot, phone="9876543210")
    receptionist.start()
    receptionist.handle("cancel my appointment")
    receptionist.handle("9876543210")
    assert receptionist.state == "CANCEL_PICK"
    reply = receptionist.handle("2")
    assert receptionist.outcome == "cancelled"
    assert "Dr. Vikram Shah" in reply
    assert store.get_appointment(first.id).status == "booked"


def test_reschedule_pick_by_number(receptionist, store):
    slot = next_working_day()
    first = book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    book(store, "Dr. Vikram Shah", slot, phone="9876543210")
    new_day = slot + timedelta(days=1)
    while new_day.weekday() == 6:
        new_day += timedelta(days=1)
    run_call(receptionist, [
        "please reschedule my appointment", "9876543210", "1",
        new_day.strftime("%Y-%m-%d %H:%M"),
    ])
    assert receptionist.outcome == "rescheduled"
    assert store.get_appointment(first.id).start == new_day


def test_reschedule_time_unparseable(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    run_call(receptionist, ["please reschedule", "9876543210"])
    assert receptionist.state == "RESCHEDULE_TIME"
    reply = receptionist.handle("blargh")
    assert "couldn't understand" in reply.lower()
    assert receptionist.state == "RESCHEDULE_TIME"


def test_reschedule_time_in_past_is_rejected(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    run_call(receptionist, ["please reschedule", "9876543210"])
    past = (now_in(KOLKATA) - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")
    reply = receptionist.handle(past)
    assert "in the past" in reply.lower()
    assert receptionist.state == "RESCHEDULE_TIME"


def test_reschedule_time_on_closed_day_is_rejected(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    run_call(receptionist, ["please reschedule", "9876543210"])
    sunday = slot
    while sunday.weekday() != 6:
        sunday += timedelta(days=1)
    reply = receptionist.handle(sunday.strftime("%Y-%m-%d %H:%M"))
    assert "closed on" in reply.lower()
    assert receptionist.state == "RESCHEDULE_TIME"


def test_reschedule_time_conflict_offers_alternatives(receptionist, store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot, phone="9876543210")
    taken = slot + timedelta(days=1)
    while taken.weekday() == 6:
        taken += timedelta(days=1)
    book(store, "Dr. Ananya Rao", taken, phone="9000000002",
         name="Other Patient")
    run_call(receptionist, ["please reschedule", "9876543210"])
    reply = receptionist.handle(taken.strftime("%Y-%m-%d %H:%M"))
    assert "is not free at" in reply.lower()
    assert receptionist.state == "RESCHEDULE_TIME"


# -- config: remaining branches ------------------------------------------

def test_find_doctor_by_full_name_and_surname(clinic):
    assert clinic.find_doctor("I want to see Dr. Ananya Rao").name == \
        "Dr. Ananya Rao"
    assert clinic.find_doctor("is Rao available?").name == "Dr. Ananya Rao"
    assert clinic.find_doctor("is Shah available?").name == "Dr. Vikram Shah"
    assert clinic.find_doctor("is Nobody available?") is None


def test_env_overrides_apply(tmp_path, monkeypatch):
    cfg = _write_config(tmp_path)
    monkeypatch.setenv("CLINIC_DB_PATH", "/tmp/override.db")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "llama3")
    settings = Settings.load(cfg)
    assert settings.database.path == "/tmp/override.db"
    assert settings.llm.provider == "ollama"
    assert settings.llm.ollama_base_url == "http://ollama:11434"
    assert settings.llm.ollama_model == "llama3"


def test_startup_rejects_negative_lead_hours():
    settings = Settings()
    settings.reminders.lead_hours = -1
    with pytest.raises(ValueError, match="reminders.lead_hours"):
        settings.validate_for_startup()


def test_startup_rejects_zero_llm_timeout():
    settings = Settings()
    settings.llm.timeout_s = 0
    with pytest.raises(ValueError, match="llm.timeout_s"):
        settings.validate_for_startup()


# -- db: remaining branches -----------------------------------------------

def test_legacy_naive_row_is_read_as_utc(tmp_path):
    path = tmp_path / "legacy.db"
    store = Store(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO appointments (patient_name, phone, doctor, reason,"
        " start, end, status, created_at) VALUES (?,?,?,?,?,?,?,?)",
        ("Legacy", "9000000001", "Dr. Ananya Rao", "X",
         "2026-11-10T10:30:00", "2026-11-10T11:00:00", "booked",
         "2026-11-09T10:00:00"))
    conn.commit()
    appt = store.get_appointment(1)
    assert appt is not None
    # Stored as naive 10:30, read as UTC -> 16:00 in Kolkata.
    assert (appt.start.hour, appt.start.minute) == (16, 0)


def test_list_appointments_filtered_by_doctor(store):
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot)
    book(store, "Dr. Vikram Shah", slot)
    only_rao = store.list_appointments(doctor="Dr. Ananya Rao")
    assert len(only_rao) == 1
    assert only_rao[0].doctor == "Dr. Ananya Rao"


# -- slots: remaining branches ---------------------------------------------

def test_next_available_returns_fewer_than_five_when_exhausted(store):
    monday_clinic = _monday_only_clinic()
    sunday = _next_monday() - timedelta(days=1)
    slots = next_available(monday_clinic, store, "Dr. Ananya Rao",
                           start_from=sunday.replace(hour=10, minute=0),
                           days_ahead=1)
    assert slots == []  # only a Sunday in range, clinic closed


def test_parse_monday_morning_when_already_past():
    monday = datetime(2026, 11, 9, 10, 0, tzinfo=KOLKATA)  # a Monday, 10am
    parsed = parse_preferred_time("monday 9am", now=monday, tz=KOLKATA)
    assert parsed is not None
    assert parsed.date() == datetime(2026, 11, 16).date()  # next Monday


def test_format_slot_naive_assumes_clinic_tz():
    assert "10:30 AM" in format_slot(datetime(2026, 11, 10, 10, 30))


# -- app: remaining branches ------------------------------------------------

def test_health_reports_ollama_when_configured(tmp_path, monkeypatch):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    settings.llm.provider = "ollama"

    class FakeResponse:
        def json(self):
            return {"models": [{"name": "llama3.1:latest"}]}

    monkeypatch.setattr(
        "receptionist.adapters.httpx.get", lambda *a, **k: FakeResponse())
    client = TestClient(create_app(settings))
    health = client.get("/health").json()
    assert health["ollama"]["reachable"] is True


def test_voice_call_to_completion_says_goodbye(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, _ = authed_client(settings)
    slot = next_working_day()
    first = client.post("/voice", data={"CallSid": "CA1",
                                        "From": "+919876543210"})
    assert "<Gather" in first.text
    for line in ["I want to book an appointment", "Riya Sharma",
                 "9876543210", "Fever",
                 slot.strftime("%Y-%m-%d %H:%M"), "yes"]:
        response = client.post("/voice", data={"CallSid": "CA1",
                                               "SpeechResult": line})
        assert response.status_code == 200
    assert "Goodbye" in response.text
    calls = client.get("/api/calls").json()
    assert len(calls) == 1
    assert calls[0]["outcome"] == "booked"


# -- entry points ------------------------------------------------------------

def test_demo_module_entry_point(tmp_path):
    cfg = _write_config(tmp_path)
    result = subprocess.run(
        [sys.executable, "-m", "receptionist.demo", "--config", str(cfg),
         "--scenario", "faq"],
        cwd=str(REPO_ROOT),
        capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0
    assert "Call outcome: faq_answered" in result.stdout


def test_cli_module_entry_point(tmp_path):
    cfg = _write_config(tmp_path)
    result = subprocess.run(
        [sys.executable, "-m", "receptionist.cli", "--config", str(cfg),
         "reminders"],
        cwd=str(REPO_ROOT),
        capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0
    assert "No reminders due." in result.stdout


def test_demo_build_calls_skips_sunday(monkeypatch):
    friday = datetime(2026, 11, 13, 9, 0, tzinfo=KOLKATA)  # a Friday
    monkeypatch.setattr("receptionist.demo.now_in", lambda tz: friday)
    calls = build_scripted_calls("Asia/Kolkata")
    # Friday + 2 days is Sunday; the target must skip to Monday.
    assert calls["reschedule"][2] == "2026-11-16 16:00"


def test_demo_interactive_eof_ends_call(monkeypatch, capsys):
    from receptionist.demo import run_interactive

    def boom(prompt=""):
        raise EOFError

    monkeypatch.setattr("builtins.input", boom)
    receptionist = Receptionist(
        ClinicConfig(
            name="T", phone="1", address="a", hours="h",
            consultation_fee="f",
            doctors=[Doctor(name="Dr. A", specialty="GP")],
            services=[], timezone="Asia/Kolkata"),
        Store(":memory:"), StubLlm())
    run_interactive(receptionist)
    assert "[Call ended]" in capsys.readouterr().out


def test_demo_seed_twice_is_idempotent(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    monkeypatch.setattr(
        sys, "argv", ["demo", "--config", str(cfg), "--seed",
                      "--scenario", "faq"])
    demo_main()
    assert "Seeded:" in capsys.readouterr().out
    monkeypatch.setattr(
        sys, "argv", ["demo", "--config", str(cfg), "--seed",
                      "--scenario", "faq"])
    demo_main()
    assert "Seeded:" not in capsys.readouterr().out  # already seeded
