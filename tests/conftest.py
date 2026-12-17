"""Shared test fixtures: a throwaway database and a small test clinic."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from receptionist.adapters import StubLlm
from receptionist.config import ClinicConfig, Doctor
from receptionist.conversation import Receptionist
from receptionist.db import Store
from receptionist.timeutil import now_in

KOLKATA = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def clinic() -> ClinicConfig:
    return ClinicConfig(
        name="Test Clinic",
        phone="+91 90000 00000",
        address="1 Test Road",
        hours="Monday to Saturday, 9:00 AM to 7:00 PM. Closed on Sundays.",
        consultation_fee="Rs. 500 for a general consultation",
        doctors=[Doctor(name="Dr. Ananya Rao", specialty="General Physician"),
                 Doctor(name="Dr. Vikram Shah", specialty="Pediatrician")],
        services=["General consultation", "Vaccination", "Blood tests"],
        slot_minutes=30,
        work_start="09:00",
        work_end="19:00",
        working_days=[0, 1, 2, 3, 4, 5],
    )


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "test.db")


@pytest.fixture
def receptionist(clinic, store) -> Receptionist:
    return Receptionist(clinic, store, StubLlm())


def next_working_day(days_ahead: int = 1) -> datetime:
    """A future date on a working day (Mon-Sat), at 10:30, aware in
    the clinic timezone (Asia/Kolkata)."""
    day = now_in(KOLKATA) + timedelta(days=days_ahead)
    while day.weekday() == 6:  # Sunday — clinic closed
        day += timedelta(days=1)
    return day.replace(hour=10, minute=30, second=0, microsecond=0)


def next_sunday(days_ahead: int = 1) -> datetime:
    """The next Sunday at 10:30, aware in the clinic timezone."""
    day = now_in(KOLKATA) + timedelta(days=days_ahead)
    while day.weekday() != 6:
        day += timedelta(days=1)
    return day.replace(hour=10, minute=30, second=0, microsecond=0)


def slot_within_lead(hours_ahead: int = 12) -> datetime:
    """A slot guaranteed inside the 24h reminder lead, any weekday:
    now + ``hours_ahead``, aware in the clinic timezone. Reminder
    logic does not care about working days (the store books without
    a closed-day check), so the weekday is irrelevant here. The old
    helper, ``next_working_day()``, lands ~46h ahead on Saturdays
    (Monday 10:30), outside the lead window — that weekend flake
    failed test_reminders_lists_due / test_reminders_send_marks_sent
    on Sat 2026-11-14. This fixture cannot drift out of the window
    no matter what day the suite runs on."""
    return now_in(KOLKATA) + timedelta(hours=hours_ahead)


def book(store: Store, doctor: str, start: datetime, name: str = "Test Patient",
         phone: str = "9876543210", minutes: int = 30):
    return store.create_appointment(
        name, phone, doctor, "Checkup", start,
        start + timedelta(minutes=minutes))


def authed_client(settings, role: str = "owner",
                  email: str = "owner@test.clinic", clinic_id: int = 1):
    """Build the app for ``settings`` and return ``(client, headers,
    app)`` with a real Bearer token for a freshly created user.

    The token is minted directly (not via POST /auth/login) so the
    login rate limit cannot flake the suite when many tests each
    build a client; the login endpoint itself is covered in
    tests/test_auth.py."""
    from fastapi.testclient import TestClient

    from receptionist.app import create_app
    from receptionist.auth import create_access_token

    app = create_app(settings)
    client = TestClient(app, raise_server_exceptions=False)
    user = app.state.auth_store.create_user(
        email, "TestPass123!", role, clinic_id)
    token = create_access_token(user, app.state.jwt_secret)
    headers = {"Authorization": f"Bearer {token}"}
    client.headers.update(headers)  # default: every call is authenticated
    return client, headers, app


# -- Postgres helpers (Step 1) -------------------------------------------
# The Postgres tests need a real server. They look for it at
# TEST_DATABASE_URL (default: the local pgserver instance on
# 127.0.0.1:54399 — see scripts/local_postgres.sh) and SKIP with a
# clear reason when it is unreachable, so the suite still runs
# (SQLite path only) on machines without Postgres. They never fake
# Postgres with SQLite: a skipped test says "skipped", not "passed".

def pg_server_available() -> bool:
    """True when a Postgres server answers at the test URL."""
    from sqlalchemy import create_engine, text

    from receptionist.pgstore import default_test_url

    try:
        engine = create_engine(default_test_url(), pool_pre_ping=True)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
        return True
    except Exception:  # noqa: BLE001 - any failure means "no server"
        return False


def pg_test_url() -> str:
    from receptionist.pgstore import default_test_url

    return default_test_url()


def pg_admin_engine():
    """Engine on the maintenance database (for CREATE/DROP DATABASE)."""
    from sqlalchemy import create_engine

    return create_engine(pg_test_url(), isolation_level="AUTOCOMMIT")


def pg_terminate_backends(conn, db_name: str) -> None:
    from sqlalchemy import text

    conn.execute(text(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = :db AND pid <> pg_backend_pid()"),
        {"db": db_name})


def pg_fresh_db(db_name: str) -> str:
    """Drop + create an empty database; return its URL."""
    from sqlalchemy import text

    engine = pg_admin_engine()
    with engine.connect() as conn:
        pg_terminate_backends(conn, db_name)
        conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    engine.dispose()
    return pg_test_url().rsplit("/", 1)[0] + "/" + db_name


def pg_drop_db(db_name: str) -> None:
    from sqlalchemy import text

    engine = pg_admin_engine()
    with engine.connect() as conn:
        pg_terminate_backends(conn, db_name)
        conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    engine.dispose()
