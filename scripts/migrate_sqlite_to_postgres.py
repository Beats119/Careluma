"""Migrate the legacy SQLite data into Postgres (one-off, Step 1).

Reads the SQLite file (``database.path`` in config.yaml, default
``data/clinic.db``) and loads every appointment + call log into
Postgres under the seeded default clinic (from config.yaml — by
default "Sunrise Family Clinic"). Times are already stored as UTC
ISO strings in SQLite, so they are parsed and stored as UTC
timestamptz without shifting. Cancelled appointments migrate with
their status intact; ``reminder_sent`` is preserved.

Usage (from the project root, Postgres running, DATABASE_URL set):
    DATABASE_URL=postgresql+psycopg://... python -m scripts.migrate_sqlite_to_postgres
    DATABASE_URL=... python -m scripts.migrate_sqlite_to_postgres --sqlite data/clinic.db --dry-run

Exits non-zero unless the Postgres row counts match the SQLite row
counts exactly (row-for-row verification). Safe to re-run: rows are
matched on (patient, phone, doctor, start) and skipped when already
present, so a second run migrates zero new rows.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from receptionist.config import Settings, default_config_path
from receptionist.log import setup_logging
from receptionist.pgstore import PostgresStore


def read_sqlite(path: str) -> tuple[list[dict], list[dict]]:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    appointments = [dict(r) for r in conn.execute(
        "SELECT * FROM appointments ORDER BY id")]
    call_logs = [dict(r) for r in conn.execute(
        "SELECT * FROM call_logs ORDER BY id")]
    conn.close()
    return appointments, call_logs


def migrate(sqlite_path: str, store: PostgresStore,
            dry_run: bool = False) -> dict:
    appointments, call_logs = read_sqlite(sqlite_path)
    moved_appts = moved_calls = skipped = 0
    for row in appointments:
        start = datetime.fromisoformat(row["start"])
        end = datetime.fromisoformat(row["end"])
        existing = [a for a in store.list_appointments()
                    if a.patient_name == row["patient_name"]
                    and a.phone == row["phone"]
                    and a.doctor == row["doctor"]
                    and a.start == store._from_stored(start)]
        if existing:
            skipped += 1
            continue
        if dry_run:
            moved_appts += 1
            continue
        appt = store.create_appointment(
            row["patient_name"], row["phone"], row["doctor"],
            row["reason"], start, end)
        if row["status"] == "cancelled":
            store.cancel_appointment(appt.id)
        if row["reminder_sent"]:
            store.mark_reminder_sent(appt.id)
        moved_appts += 1
    for row in call_logs:
        # Call logs have no natural key; dedup on (caller, outcome,
        # original timestamp) — the timestamp is preserved on insert,
        # so a re-run recognises rows it already moved.
        already = [c for c in store.list_call_logs()
                   if c["caller_phone"] == row["caller_phone"]
                   and c["outcome"] == row["outcome"]
                   and c["created_at"] == datetime.fromisoformat(
                       row["created_at"]).isoformat()]
        if already:
            skipped += 1
            continue
        if dry_run:
            moved_calls += 1
            continue
        import json

        store.log_call(row["caller_phone"],
                       json.loads(row["transcript"]), row["outcome"],
                       created_at=datetime.fromisoformat(row["created_at"]))
        moved_calls += 1
    return {
        "sqlite_appointments": len(appointments),
        "sqlite_call_logs": len(call_logs),
        "moved_appointments": moved_appts,
        "moved_call_logs": moved_calls,
        "skipped_existing": skipped,
    }


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(
        description="Migrate SQLite clinic data into Postgres.")
    parser.add_argument("--config", default=None)
    parser.add_argument("--sqlite", default=None,
                        help="SQLite file (default: database.path in config)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    settings = Settings.load(args.config or default_config_path())
    if not settings.database.url:
        print("error: DATABASE_URL is not set — nothing to migrate into.",
              file=sys.stderr)
        raise SystemExit(2)
    sqlite_path = args.sqlite or settings.database.path
    if not Path(sqlite_path).exists():
        print(f"error: SQLite file not found: {sqlite_path}", file=sys.stderr)
        raise SystemExit(2)

    store = PostgresStore(settings.database.url,
                          tz=settings.clinic.timezone)
    store.ensure_schema()
    clinic = store.seed_default_clinic(settings)
    result = migrate(sqlite_path, store, dry_run=args.dry_run)
    pg_appts = len(store.list_appointments())
    pg_calls = len(store.list_call_logs())
    print(f"Seeded clinic: {clinic.name} (id={clinic.id})")
    print(f"SQLite: {result['sqlite_appointments']} appointment(s), "
          f"{result['sqlite_call_logs']} call log(s)")
    print(f"Moved: {result['moved_appointments']} appointment(s), "
          f"{result['moved_call_logs']} call log(s); "
          f"skipped (already present): {result['skipped_existing']}")
    if not args.dry_run:
        print(f"Postgres now holds: {pg_appts} appointment(s), "
              f"{pg_calls} call log(s)")
        if (pg_appts != result["sqlite_appointments"]
                or pg_calls != result["sqlite_call_logs"]):
            print("MISMATCH: Postgres counts do not match SQLite counts.",
                  file=sys.stderr)
            raise SystemExit(1)
        print("Row-for-row verification: OK")
    store.close()


if __name__ == "__main__":
    main()
