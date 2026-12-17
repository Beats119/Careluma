"""CLI commands, run exactly like a user would run them."""

from __future__ import annotations

import sys

import pytest

from receptionist.cli import main as cli_main
from receptionist.db import Store
from tests.conftest import book, next_sunday, next_working_day, slot_within_lead


def _write_config(tmp_path, db_name="cli.db", provider="stub"):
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
    - name: "Dr. Vikram Shah"
      specialty: "Pediatrician"
  services: ["General consultation"]
  slot_minutes: 30
  work_start: "09:00"
  work_end: "19:00"
  working_days: [0, 1, 2, 3, 4, 5]
  timezone: "Asia/Kolkata"
llm:
  provider: "{provider}"
reminders:
  lead_hours: 24
database:
  path: "{tmp_path / db_name}"
""")
    return cfg


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["cli", *argv])


def test_reminders_dry_run_empty(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    _run(monkeypatch, "--config", str(cfg), "reminders")
    cli_main()
    out = capsys.readouterr().out
    assert "No reminders due." in out


def test_reminders_lists_due(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    store = Store(tmp_path / "cli.db")
    slot = slot_within_lead()
    book(store, "Dr. Ananya Rao", slot)
    store.close()
    _run(monkeypatch, "--config", str(cfg), "reminders")
    cli_main()
    out = capsys.readouterr().out
    assert "Test Patient" in out
    assert "1 reminder(s) due" in out


def test_reminders_send_marks_sent(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    store = Store(tmp_path / "cli.db")
    slot = slot_within_lead()
    appt = book(store, "Dr. Ananya Rao", slot)
    store.close()
    _run(monkeypatch, "--config", str(cfg), "reminders", "--send")
    cli_main()
    out = capsys.readouterr().out
    assert "Sent 1 reminder(s)." in out
    assert "[SMS to 9876543210]" in out
    assert Store(tmp_path / "cli.db").get_appointment(appt.id).reminder_sent


def test_slots_lists_free_times(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    day = next_working_day()
    _run(monkeypatch, "--config", str(cfg), "slots",
         "--date", day.strftime("%Y-%m-%d"))
    cli_main()
    out = capsys.readouterr().out
    assert "09:00 AM" in out
    assert "06:30 PM" in out


def test_slots_sunday_has_none(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    sunday = next_sunday()
    _run(monkeypatch, "--config", str(cfg), "slots",
         "--date", sunday.strftime("%Y-%m-%d"))
    cli_main()
    assert "No free slots" in capsys.readouterr().out


def test_slots_bad_date_is_a_clear_error(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    _run(monkeypatch, "--config", str(cfg), "slots", "--date", "tomorrow")
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 2
    assert "YYYY-MM-DD" in capsys.readouterr().err


def test_slots_for_named_doctor(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    store = Store(tmp_path / "cli.db")
    slot = next_working_day()
    book(store, "Dr. Ananya Rao", slot)
    store.close()
    _run(monkeypatch, "--config", str(cfg), "slots",
         "--date", slot.strftime("%Y-%m-%d"),
         "--doctor", "Dr. Ananya Rao")
    cli_main()
    out = capsys.readouterr().out
    assert "10:30 AM" not in out  # that slot is taken for this doctor
    assert "11:00 AM" in out


def test_doctor_stub_reports_available(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    _run(monkeypatch, "--config", str(cfg), "doctor")
    cli_main()
    out = capsys.readouterr().out
    assert "LLM provider: stub" in out
    assert "Stub LLM" in out


def test_doctor_ollama_reports_health(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path, provider="ollama")

    class FakeResponse:
        def json(self):
            return {"models": [{"name": "llama3.1:latest"}]}

    monkeypatch.setattr(
        "receptionist.adapters.httpx.get", lambda *a, **k: FakeResponse())
    _run(monkeypatch, "--config", str(cfg), "doctor")
    cli_main()
    out = capsys.readouterr().out
    assert "LLM provider: ollama" in out
    assert "True" in out
