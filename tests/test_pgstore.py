"""Postgres store: CRUD, UTC storage, the double-booking race,
RLS tenant isolation, audit trail, migration, Alembic.

These tests need a REAL Postgres server (see scripts/local_postgres.sh)
and SKIP — loudly, not silently — when none is reachable. Nothing
here ever runs against SQLite and calls it Postgres.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import uuid
from datetime import UTC, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from receptionist.config import ClinicConfig, Doctor, Settings
from receptionist.db import ConflictError, Store
from receptionist.models import create_app_role
from receptionist.pgstore import PostgresStore
from scripts.migrate_sqlite_to_postgres import migrate
from tests.conftest import (
    next_working_day,
    pg_server_available,
    pg_test_url,
)

pytestmark = pytest.mark.skipif(
    not pg_server_available(),
    reason="no Postgres server at TEST_DATABASE_URL — "
           "start it with scripts/local_postgres.sh")

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_URL = pg_test_url()
DB_NAME = "clinic_step1_test"
APP_ROLE_PASSWORD = "test-app-password"


def _fresh_db(db_name: str) -> str:
    from tests.conftest import pg_fresh_db

    return pg_fresh_db(db_name)


def _drop_db(db_name: str) -> None:
    from tests.conftest import pg_drop_db

    return pg_drop_db(db_name)


@pytest.fixture(scope="module")
def pg_db_url():
    url = _fresh_db(DB_NAME)
    yield url
    _drop_db(DB_NAME)


@pytest.fixture
def pg_store(pg_db_url):
    """One fresh clinic per test (same shared DB, so every count
    assertion is exact), as the owner. Tests that need the
    restricted role build their own store from ``app_role_url``."""
    store = PostgresStore(pg_db_url, tz="Asia/Kolkata")
    store.ensure_schema()
    store.seed_default_clinic(Settings())
    clinic = store.create_clinic(ClinicConfig(
        name=f"Test Clinic {uuid.uuid4().hex[:8]}",
        doctors=[Doctor(name="Dr. Ananya Rao", specialty="General Physician"),
                 Doctor(name="Dr. Vikram Shah", specialty="Pediatrician")]))
    scoped = store.for_clinic(clinic.id)
    yield scoped
    store.close()


@pytest.fixture(scope="module")
def app_role_url(pg_db_url):
    owner = PostgresStore(pg_db_url, tz="Asia/Kolkata")
    owner.ensure_schema()
    with owner.engine.begin() as conn:
        create_app_role(conn, "receptionist_app", APP_ROLE_PASSWORD)
    owner.close()
    base = pg_db_url.rsplit("@", 1)[1]  # host:port/db
    return (f"postgresql+psycopg://receptionist_app:{APP_ROLE_PASSWORD}@"
            f"{base}")


def _slot(days_ahead=1):
    return next_working_day(days_ahead=days_ahead)


# -- basics ---------------------------------------------------------------

def test_pgstore_rejects_non_postgres_url():
    with pytest.raises(ValueError, match="postgresql://"):
        PostgresStore("sqlite:///tmp/x.db")


def test_crud_roundtrip_pg(pg_store):
    slot = _slot()
    appt = pg_store.create_appointment(
        "Riya Sharma", "9876543210", "Dr. Ananya Rao", "Fever",
        slot, slot + timedelta(minutes=30))
    assert appt.id > 0
    assert appt.status == "booked"
    assert pg_store.get_appointment(appt.id).patient_name == "Riya Sharma"
    assert [a.id for a in pg_store.find_by_phone("9876543210")] == [appt.id]
    assert len(pg_store.list_appointments()) == 1

    moved = pg_store.reschedule_appointment(
        appt.id, slot + timedelta(days=1),
        slot + timedelta(days=1, minutes=30))
    assert moved.start == slot + timedelta(days=1)
    assert moved.reminder_sent is False

    pg_store.mark_reminder_sent(appt.id)
    assert pg_store.get_appointment(appt.id).reminder_sent is True

    cancelled = pg_store.cancel_appointment(appt.id)
    assert cancelled.status == "cancelled"
    assert pg_store.find_by_phone("9876543210") == []
    assert pg_store.cancel_appointment(appt.id) is None  # already cancelled
    assert pg_store.get_appointment(999999) is None


def test_stored_times_are_utc(pg_store):
    slot = _slot()
    appt = pg_store.create_appointment(
        "UTC Check", "9876543210", "Dr. Ananya Rao", "Checkup",
        slot, slot + timedelta(minutes=30))
    with pg_store.engine.connect() as conn:
        raw = conn.execute(
            text('SELECT "start", "end" FROM appointments_pg '
                 "WHERE id = :id"),
            {"id": appt.id}).fetchone()
    assert raw[0].tzinfo is not None
    assert raw[0].utcoffset() == timedelta(0)
    assert raw[0] == slot.astimezone(UTC)
    # What the app returns is clinic-local, like the SQLite store.
    assert appt.start.tzinfo is not None
    assert appt.start.hour == slot.hour


def test_call_logs_pg(pg_store):
    call_id = pg_store.log_call(
        "9876543210", [{"speaker": "patient", "text": "hi"}],
        "faq_answered")
    logs = pg_store.list_call_logs()
    assert len(logs) == 1
    assert logs[0]["id"] == call_id
    assert logs[0]["outcome"] == "faq_answered"
    assert logs[0]["transcript"][0]["text"] == "hi"


# -- the race ---------------------------------------------------------------

def test_double_booking_race_pg(pg_store):
    slot = _slot(days_ahead=3)
    results: list = []
    errors: list = []

    def attempt(i: int):
        try:
            results.append(pg_store.create_appointment(
                f"Patient {i}", f"900000000{i}", "Dr. Ananya Rao",
                "Race", slot, slot + timedelta(minutes=30)))
        except ConflictError as exc:
            errors.append(exc)

    threads = [threading.Thread(target=attempt, args=(i,))
               for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 1
    assert len(errors) == 4
    # A different doctor at the same time is still fine.
    other = pg_store.create_appointment(
        "Other Doctor", "9000000099", "Dr. Vikram Shah", "Race",
        slot, slot + timedelta(minutes=30))
    assert other.id != results[0].id


def test_reschedule_into_taken_slot_conflicts_pg(pg_store):
    slot = _slot(days_ahead=2)
    first = pg_store.create_appointment(
        "First", "9000000001", "Dr. Ananya Rao", "Checkup",
        slot, slot + timedelta(minutes=30))
    second = pg_store.create_appointment(
        "Second", "9000000002", "Dr. Ananya Rao", "Checkup",
        slot + timedelta(hours=1), slot + timedelta(hours=1, minutes=30))
    with pytest.raises(ConflictError):
        pg_store.reschedule_appointment(
            second.id, slot, slot + timedelta(minutes=30))
    assert pg_store.get_appointment(first.id).status == "booked"


# -- audit --------------------------------------------------------------------

def test_audit_log_records_booking_actions(pg_store):
    slot = _slot(days_ahead=4)
    appt = pg_store.create_appointment(
        "Audit Me", "9876543210", "Dr. Ananya Rao", "Checkup",
        slot, slot + timedelta(minutes=30), actor="owner@clinic.in")
    pg_store.reschedule_appointment(
        appt.id, slot + timedelta(days=1),
        slot + timedelta(days=1, minutes=30), actor="owner@clinic.in")
    pg_store.cancel_appointment(appt.id, actor="owner@clinic.in")
    rows = pg_store.list_audit()
    actions = [r["action"] for r in rows]
    assert actions == ["booking_cancelled", "booking_rescheduled",
                       "booking_created"]
    assert all(r["actor"] == "owner@clinic.in" for r in rows)
    # No patient phone number anywhere in the audit trail.
    assert "9876543210" not in json.dumps(rows)


# -- RLS ------------------------------------------------------------------------

def test_rls_restricted_role_isolation(pg_store, app_role_url):
    import psycopg

    slot = _slot(days_ahead=5)
    clinic_a = pg_store.clinic_id
    clinic_b = pg_store.create_clinic(ClinicConfig(
        name=f"Second Clinic {uuid.uuid4().hex[:8]}",
        doctors=[Doctor(name="Dr. B", specialty="GP")]))
    pg_store.create_appointment(
        "A Patient", "9000000001", "Dr. Ananya Rao", "Checkup",
        slot, slot + timedelta(minutes=30))
    pg_store.for_clinic(clinic_b.id).create_appointment(
        "B Patient", "9000000002", "Dr. B", "Checkup",
        slot, slot + timedelta(minutes=30))

    # The restricted role, scoped to clinic A, sees only A's rows —
    # through the store and through raw SQL alike.
    a_appt_id = pg_store.list_appointments()[0].id
    restricted_a = PostgresStore(app_role_url, tz="Asia/Kolkata",
                                 clinic_id=clinic_a)
    assert [a.patient_name for a in restricted_a.list_appointments()] == \
        ["A Patient"]
    assert restricted_a.for_clinic(clinic_b.id).get_appointment(
        a_appt_id) is None
    restricted_a.close()

    conn = psycopg.connect(app_role_url.replace("+psycopg", ""))
    try:
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM appointments_pg")
        assert cur.fetchone()[0] == 0  # GUC unset -> sees nothing
        # SET takes no bind parameters; the ids are ints from our own
        # DB, so interpolating them is safe here.
        cur.execute(f"SET app.current_clinic_id = {clinic_a}")
        cur.execute("SELECT patient_name FROM appointments_pg")
        assert [r[0] for r in cur.fetchall()] == ["A Patient"]
        cur.execute(f"SET app.current_clinic_id = {clinic_b.id}")
        cur.execute("SELECT patient_name FROM appointments_pg")
        assert [r[0] for r in cur.fetchall()] == ["B Patient"]
        # Cross-clinic INSERT is refused by the WITH CHECK policy:
        # GUC says clinic A, the row claims clinic B. (Raw psycopg
        # raises the native error, not SQLAlchemy's DBAPIError.)
        cur.execute(f"SET app.current_clinic_id = {clinic_a}")
        with pytest.raises(psycopg.errors.InsufficientPrivilege,
                           match="row-level security"):
            cur.execute(
                "INSERT INTO appointments_pg (clinic_id, patient_name, "
                "phone, doctor, reason, \"start\", \"end\", status, "
                "reminder_sent, created_at) "
                "VALUES (%s, 'Sneaky', '9000000003', 'Dr. Ananya Rao', '', "
                "now(), now(), 'booked', false, now())", (clinic_b.id,))
            conn.commit()
        conn.rollback()
    finally:
        conn.close()


def test_restricted_role_cannot_provision_clinics(pg_store, app_role_url):
    restricted = PostgresStore(app_role_url, tz="Asia/Kolkata",
                               clinic_id=pg_store.clinic_id)
    with pytest.raises(DBAPIError):
        restricted.create_clinic(ClinicConfig(name="Sneaky Clinic"))
    restricted.close()


def test_login_lookup_works_under_restricted_role(pg_store, app_role_url):
    pg_store.auth.create_user("rls@login.test", "Secret123!", "owner",
                              pg_store.clinic_id)
    restricted_store = PostgresStore(
        app_role_url, tz="Asia/Kolkata", clinic_id=pg_store.clinic_id)
    try:
        restricted_auth_store = restricted_store.auth
        user = restricted_auth_store.authenticate(
            "rls@login.test", "Secret123!")
        assert user.email == "rls@login.test"
        # ...but the restricted role cannot read another clinic's users
        # through the normal scoped query.
        assert restricted_auth_store.list_users(999999) == []
        # Unknown email -> None, and authenticate rejects it.
        assert restricted_auth_store.get_by_email(
            "nobody@login.test") is None
        from receptionist.auth import InvalidCredentialsError

        with pytest.raises(InvalidCredentialsError):
            restricted_auth_store.authenticate(
                "nobody@login.test", "Secret123!")
    finally:
        restricted_store.close()


# -- migration ------------------------------------------------------------------

def test_migration_sqlite_to_postgres_row_for_row(tmp_path, pg_store):
    sqlite_path = tmp_path / "legacy.db"
    legacy = Store(sqlite_path)
    slot = _slot(days_ahead=6)
    kept = legacy.create_appointment(
        "Keep Me", "9000000001", "Dr. Ananya Rao", "Checkup",
        slot, slot + timedelta(minutes=30))
    gone = legacy.create_appointment(
        "Cancel Me", "9000000002", "Dr. Vikram Shah", "Checkup",
        slot, slot + timedelta(minutes=30))
    legacy.cancel_appointment(gone.id)
    legacy.mark_reminder_sent(kept.id)
    legacy.log_call("9000000001", [{"speaker": "patient", "text": "hi"}],
                    "booked")
    legacy.log_call("9000000002", [], "cancelled")
    legacy.close()

    result = migrate(str(sqlite_path), pg_store)
    assert result["sqlite_appointments"] == 2
    assert result["sqlite_call_logs"] == 2
    assert result["moved_appointments"] == 2
    assert result["moved_call_logs"] == 2

    moved = pg_store.list_appointments()
    assert len(moved) == 2
    by_name = {a.patient_name: a for a in moved}
    assert by_name["Keep Me"].status == "booked"
    assert by_name["Keep Me"].reminder_sent is True
    assert by_name["Cancel Me"].status == "cancelled"
    assert by_name["Keep Me"].start == slot
    assert len(pg_store.list_call_logs()) == 2

    # Re-running the migration is a no-op (idempotent).
    again = migrate(str(sqlite_path), pg_store)
    assert again["moved_appointments"] == 0
    assert again["moved_call_logs"] == 0
    assert again["skipped_existing"] == 4  # 2 appointments + 2 call logs
    assert len(pg_store.list_appointments()) == 2
    assert len(pg_store.list_call_logs()) == 2


# -- Alembic ----------------------------------------------------------------------

def test_alembic_upgrade_head_creates_schema():
    db_name = "clinic_step1_alembic"
    url = _fresh_db(db_name)
    try:
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(REPO_ROOT),
            env={**dict(os.environ), "DATABASE_URL": url},
            capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 0, result.stdout + result.stderr
        engine = create_engine(url)
        with engine.connect() as conn:
            tables = {r[0] for r in conn.execute(text(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = 'public'"))}
            assert {"clinics", "users", "appointments_pg",
                    "call_logs_pg", "audit_log"} <= tables
            policies = conn.execute(text(
                "SELECT count(*) FROM pg_policies")).fetchone()[0]
            assert policies >= 5  # one per tenant table (+ audit x2)
            fn = conn.execute(text(
                "SELECT count(*) FROM pg_proc WHERE proname = "
                "'auth_get_user_by_email'")).fetchone()[0]
            assert fn == 1
        engine.dispose()
    finally:
        _drop_db(db_name)
