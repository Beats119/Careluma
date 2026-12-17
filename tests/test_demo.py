"""Demo scenarios, run exactly like a user would run them."""

from __future__ import annotations

import sys

from receptionist.demo import main as demo_main


def _write_config(tmp_path):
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
  provider: "stub"
reminders:
  lead_hours: 24
database:
  path: "{tmp_path / 'demo.db'}"
""")
    return cfg


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["demo", *argv])


def test_scripted_runs_book_reschedule_cancel(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    _run(monkeypatch, "--config", str(cfg), "--scripted")
    demo_main()
    out = capsys.readouterr().out
    assert "=== Scenario: booking ===" in out
    assert "confirmed for" in out
    assert "Call outcome: booked" in out
    assert "=== Scenario: reschedule ===" in out
    assert "has been moved to" in out
    assert "Call outcome: rescheduled" in out
    assert "=== Scenario: cancel ===" in out
    assert "has been cancelled" in out
    assert "Call outcome: cancelled" in out


def test_scenario_faq_only(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    _run(monkeypatch, "--config", str(cfg), "--scenario", "faq")
    demo_main()
    out = capsys.readouterr().out
    assert "Mon-Sat 9-7" in out
    assert "1 Test Road" in out
    assert "Rs. 500" in out
    assert "Call outcome: faq_answered" in out
    assert "confirmed for" not in out  # no booking happened


def test_scenario_booking_only(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    _run(monkeypatch, "--config", str(cfg), "--scenario", "booking")
    demo_main()
    out = capsys.readouterr().out
    assert "Call outcome: booked" in out
    assert "Scenario: cancel" not in out


def test_seed_prefills_a_booking(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    _run(monkeypatch, "--config", str(cfg), "--seed", "--scenario", "faq")
    demo_main()
    assert "Seeded:" in capsys.readouterr().out


def test_interactive_quits_cleanly(tmp_path, monkeypatch, capsys):
    cfg = _write_config(tmp_path)
    lines = iter(["I want to book an appointment", "quit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(lines))
    _run(monkeypatch, "--config", str(cfg))
    demo_main()
    out = capsys.readouterr().out
    assert "[Call ended]" in out
    assert "Call outcome:" in out
