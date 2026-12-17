"""Command-line tools for the clinic.

Usage:
    python -m receptionist.cli reminders [--send]
        List appointments due a reminder. With --send, actually send
        them (stub SMS prints them by default) and mark them sent.
        Reads from Postgres when DATABASE_URL is set, else SQLite.

    python -m receptionist.cli slots --date 2026-11-10 [--doctor "Dr. Ananya Rao"]
        Show free slots for a day.

    python -m receptionist.cli doctor
        Check the configured LLM (Ollama) is reachable.

    python -m receptionist.cli create-user --email owner@clinic.in \\
            --password '...' --role owner [--clinic-id 1]
        Create a login account. Operator-only: there is no
        self-registration. On Postgres the user belongs to the named
        clinic; on the SQLite fallback the clinic is the single
        local clinic (id 1).
"""

from __future__ import annotations

import argparse
import getpass
import sys
from datetime import date

from .adapters import build_llm
from .auth import AuthStore
from .config import Settings, default_config_path
from .log import setup_logging
from .pgstore import PostgresStore
from .reminders import (
    due_reminders,
    reminder_text,
    send_due_reminders_detailed,
)
from .slots import available_slots
from .sms import build_sms_sender
from .store_factory import build_auth_store, build_store
from .whatsapp import build_whatsapp_client


def _clinic_id_for(store, args) -> int:
    if isinstance(store, PostgresStore):
        return args.clinic_id or store.clinic_id
    return 1


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="Clinic receptionist CLI")
    parser.add_argument("--config", default=None, help="path to config.yaml")
    sub = parser.add_subparsers(dest="command", required=True)

    p_rem = sub.add_parser("reminders", help="list/send due reminders")
    p_rem.add_argument("--send", action="store_true",
                       help="actually send (default is dry-run list)")
    p_rem.add_argument("--clinic-id", type=int, default=None,
                       help="Postgres clinic id (default: seeded clinic)")

    p_slots = sub.add_parser("slots", help="show free slots for a day")
    p_slots.add_argument("--date", required=True, help="YYYY-MM-DD")
    p_slots.add_argument("--doctor", default=None)
    p_slots.add_argument("--clinic-id", type=int, default=None,
                         help="Postgres clinic id (default: seeded clinic)")

    sub.add_parser("doctor", help="check the LLM backend")

    p_user = sub.add_parser("create-user", help="create a login account")
    p_user.add_argument("--email", required=True)
    p_user.add_argument("--password", default=None,
                        help="omit to be prompted (never pass --password "
                             "on a shared shell history if avoidable)")
    p_user.add_argument("--role", default="receptionist",
                        choices=["owner", "doctor", "receptionist"])
    p_user.add_argument("--clinic-id", type=int, default=None,
                        help="Postgres clinic id (default: seeded clinic)")

    args = parser.parse_args()
    settings = Settings.load(args.config or default_config_path())
    store = build_store(settings)

    if args.command == "reminders":
        scoped = (store.for_clinic(_clinic_id_for(store, args))
                  if isinstance(store, PostgresStore) else store)
        if args.send:
            sender = build_sms_sender()
            # WhatsApp first when configured (and the patient opted
            # in); the dispatcher falls back to SMS per reminder.
            whatsapp = build_whatsapp_client(settings)
            if whatsapp is None:
                print("WhatsApp not configured — sending via SMS.")
            results = send_due_reminders_detailed(
                scoped, sender, settings.clinic.name,
                lead_hours=settings.reminders.lead_hours,
                tz=settings.clinic.timezone,
                whatsapp_client=whatsapp,
                enforce_window=settings.compliance.enforce_sending_window,
                window_start=settings.compliance.window_start,
                window_end=settings.compliance.window_end,
                window_tz=settings.compliance.window_tz)
            for result in results:
                appt = result.appointment
                print(f"- {appt.patient_name} ({appt.phone}): "
                      f"{appt.doctor}, {appt.start:%a %d %b %I:%M %p} "
                      f"[{result.channel}]")
            sent = sum(1 for r in results if r.ok)
            failed = sum(1 for r in results if not r.ok)
            print(f"Sent {sent} reminder(s).")
            if failed:
                print(f"{failed} reminder(s) failed to send "
                      "(see the log/audit trail).")
        else:
            due = due_reminders(scoped, settings.reminders.lead_hours,
                                tz=settings.clinic.timezone)
            if not due:
                print("No reminders due.")
            for appt in due:
                print(f"- {appt.patient_name} ({appt.phone}): "
                      f"{appt.doctor}, {appt.start:%a %d %b %I:%M %p}")
                print(f"  message: {reminder_text(appt, settings.clinic.name)}")
            print(f"\n{len(due)} reminder(s) due. Re-run with --send to send.")

    elif args.command == "slots":
        scoped = (store.for_clinic(_clinic_id_for(store, args))
                  if isinstance(store, PostgresStore) else store)
        try:
            day = date.fromisoformat(args.date)
        except ValueError:
            print(f"error: --date must be YYYY-MM-DD, got {args.date!r}.",
                  file=sys.stderr)
            raise SystemExit(2) from None
        doctor = args.doctor or settings.clinic.doctors[0].name
        free = available_slots(settings.clinic, scoped, day, doctor)
        if not free:
            print(f"No free slots for {doctor} on {day.isoformat()} "
                  "(clinic closed or fully booked).")
        for slot in free:
            print(f"- {slot:%I:%M %p}")

    elif args.command == "doctor":
        llm = build_llm(settings.llm.provider, settings.llm.ollama_base_url,
                        settings.llm.ollama_model, settings.llm.timeout_s)
        print(f"LLM provider: {settings.llm.provider}")
        if hasattr(llm, "health"):
            print(llm.health())  # type: ignore[attr-defined]
        else:
            print("Stub LLM: deterministic, always available.")

    elif args.command == "create-user":
        password = args.password or getpass.getpass("Password: ")
        auth_store: AuthStore = build_auth_store(settings)
        try:
            user = auth_store.create_user(
                args.email, password, args.role,
                _clinic_id_for(store, args))
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            raise SystemExit(2) from None
        print(f"Created user {user.email} (role={user.role}, "
              f"clinic_id={user.clinic_id}).")


if __name__ == "__main__":  # pragma: no cover - exercised by subprocess tests
    main()
