"""Step 1 gap coverage: the branches the feature tests don't reach —
CLI create-user, pgstore filters/edge cases, role creation, env
config, and the Postgres login-audit path.
"""

from __future__ import annotations

import sys
from datetime import UTC, timedelta

import pytest
from sqlalchemy import create_engine, text

from receptionist.auth import create_access_token, create_refresh_token
from receptionist.config import Settings
from receptionist.models import Role, _valid_role, create_app_role
from receptionist.pgstore import (
    PostgresStore,
    default_test_url,
    postgres_url_from_env,
)
from receptionist.store_factory import build_jwt_secret
from tests.conftest import (
    authed_client,
    next_working_day,
    pg_server_available,
)
from tests.test_pgstore import _drop_db, _fresh_db

# -- CLI create-user (SQLite mode) -------------------------------------------

def _write_config(tmp_path, db_name="cli1.db"):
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


def test_cli_create_user_and_duplicate_is_an_error(tmp_path, monkeypatch,
                                                   capsys):
    from receptionist.cli import main as cli_main

    cfg = _write_config(tmp_path)
    monkeypatch.setattr(
        sys, "argv", ["cli", "--config", str(cfg), "create-user",
                      "--email", "new@test.clinic", "--password", "Secret123!",
                      "--role", "owner"])
    cli_main()
    out = capsys.readouterr().out
    assert "Created user new@test.clinic (role=owner, clinic_id=1)" in out
    # Second run with the same email fails cleanly.
    monkeypatch.setattr(
        sys, "argv", ["cli", "--config", str(cfg), "create-user",
                      "--email", "new@test.clinic", "--password", "Secret123!",
                      "--role", "owner"])
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 2
    assert "already exists" in capsys.readouterr().err


def test_cli_create_user_prompts_when_no_password(tmp_path, monkeypatch,
                                                 capsys):
    from receptionist.cli import main as cli_main

    cfg = _write_config(tmp_path)
    monkeypatch.setattr("receptionist.cli.getpass.getpass",
                        lambda prompt: "Prompted123!")
    monkeypatch.setattr(
        sys, "argv", ["cli", "--config", str(cfg), "create-user",
                      "--email", "prompted@test.clinic", "--role", "doctor"])
    cli_main()
    assert "Created user prompted@test.clinic" in capsys.readouterr().out


# -- config env overrides + jwt secret resolution ------------------------------

def test_database_url_and_jwt_secret_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://x@y/db")
    monkeypatch.setenv("JWT_SECRET", "env-secret")
    settings = Settings.load()
    assert settings.database.url == "postgresql+psycopg://x@y/db"
    assert settings.auth.jwt_secret == "env-secret"
    assert build_jwt_secret(settings) == "env-secret"


def test_build_jwt_secret_ephemeral_when_unset():
    settings = Settings()
    assert settings.auth.jwt_secret is None
    secret = build_jwt_secret(settings)
    assert len(secret) > 20


def test_postgres_url_from_env(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert postgres_url_from_env() is None
    monkeypatch.setenv("DATABASE_URL", "  ")
    assert postgres_url_from_env() is None
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://x@y/db")
    assert postgres_url_from_env() == "postgresql+psycopg://x@y/db"


def test_default_test_url_env_override(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+psycopg://a@b/c")
    assert default_test_url() == "postgresql+psycopg://a@b/c"


# -- models: roles ---------------------------------------------------------------

def test_role_enum_and_invalid_role_names():
    assert Role("owner") is Role.OWNER
    with pytest.raises(ValueError):
        _valid_role("bad-role!")
    with pytest.raises(ValueError):
        _valid_role("1abc")
    assert _valid_role("receptionist_app") == "receptionist_app"


@pytest.mark.skipif(not pg_server_available(),
                    reason="no Postgres server at TEST_DATABASE_URL")
def test_create_app_role_requires_password_and_is_idempotent():
    db_name = "clinic_step1_roles"
    url = _fresh_db(db_name)
    try:
        engine = create_engine(url)
        _schema_store = PostgresStore(url, tz="Asia/Kolkata")
        _schema_store.ensure_schema()
        _schema_store.close()
        with engine.begin() as conn:
            with pytest.raises(ValueError, match="password"):
                create_app_role(conn, "some_role", None)
            with pytest.raises(ValueError, match="invalid role"):
                create_app_role(conn, "bad-role!", "pw")
            create_app_role(conn, "role_one", "pw-one")
            create_app_role(conn, "role_one", "pw-one")  # idempotent
            row = conn.execute(text(
                "SELECT 1 FROM pg_roles WHERE rolname = 'role_one'")
            ).fetchone()
            assert row is not None
        engine.dispose()
    finally:
        _drop_db(db_name)


# -- pgstore edge cases ----------------------------------------------------------

@pytest.mark.skipif(not pg_server_available(),
                    reason="no Postgres server at TEST_DATABASE_URL")
def test_pgstore_edges():
    from tests.conftest import pg_fresh_db

    url = pg_fresh_db("clinic_step1_edges")
    try:
        store = PostgresStore(url, tz="Asia/Kolkata")
        store.ensure_schema()
        first = store.seed_default_clinic(Settings())
        second = store.seed_default_clinic(Settings())
        assert first.id == second.id  # idempotent seeding
        assert store.get_clinic(first.id).name == "Sunrise Family Clinic"
        assert store.get_clinic(999999) is None

        # Standalone audit row (system event, no clinic). It is
        # stored with NULL clinic_id, so the clinic-scoped listing
        # correctly omits it — verify it with a direct query.
        store.log_audit(actor="login@test.clinic", action="login_failed",
                        entity_type="auth")
        with store.engine.connect() as conn:
            count = conn.execute(text(
                "SELECT count(*) FROM audit_log WHERE action = "
                "'login_failed' AND clinic_id IS NULL")).fetchone()[0]
        assert count == 1

        slot = next_working_day(days_ahead=2)
        # Bad interval rejected.
        with pytest.raises(ValueError, match="before its end"):
            store.create_appointment("X", "9000000001", "Dr. Ananya Rao",
                                     "", slot, slot)
        appt = store.create_appointment(
            "Filter Me", "9000000001", "Dr. Ananya Rao", "Checkup",
            slot, slot + timedelta(minutes=30))
        other = store.create_appointment(
            "Other Doc", "9000000002", "Dr. Vikram Shah", "Checkup",
            slot, slot + timedelta(minutes=30))
        assert [a.id for a in store.list_appointments(
            doctor="Dr. Ananya Rao")] == [appt.id]
        assert [a.id for a in store.list_appointments(
            status="cancelled")] == []
        store.cancel_appointment(appt.id)
        assert [a.id for a in store.list_appointments(
            status="cancelled")] == [appt.id]
        # _overlaps_utc compat path.
        assert store._overlaps_utc(
            "Dr. Vikram Shah",
            other.start.astimezone(UTC).isoformat(),
            other.end.astimezone(UTC).isoformat()) is True
        # Reschedule errors.
        with pytest.raises(ValueError, match="No appointment"):
            store.reschedule_appointment(
                999999, slot, slot + timedelta(minutes=30))
        with pytest.raises(ValueError, match="cancelled"):
            store.reschedule_appointment(
                appt.id, slot, slot + timedelta(minutes=30))
        # mark_reminder_sent on a missing id is a silent no-op.
        store.mark_reminder_sent(999999)
        # for_clinic shares the engine but scopes the clinic.
        assert store.for_clinic(first.id).clinic_id == first.id
        store.close()
    finally:
        _drop_db("clinic_step1_edges")


@pytest.mark.skipif(not pg_server_available(),
                    reason="no Postgres server at TEST_DATABASE_URL")
def test_cli_reminders_on_postgres(tmp_path, monkeypatch, capsys):
    """CLI reminders/slots read from Postgres when DATABASE_URL is set,
    and --clinic-id picks the clinic (covers _clinic_id_for)."""
    from tests.conftest import pg_fresh_db

    url = pg_fresh_db("clinic_step1_cli")
    try:
        cfg = _write_config(tmp_path, db_name="pgcli.db")
        monkeypatch.setenv("DATABASE_URL", url)
        # Seed with the SAME config the CLI will load, so the
        # appointment lands in the clinic the CLI reads.
        settings = Settings.load(str(cfg))
        from receptionist.pgstore import PostgresStore

        store = PostgresStore(url, tz=settings.clinic.timezone)
        store.ensure_schema()
        store.seed_default_clinic(settings)
        from tests.conftest import slot_within_lead

        slot = slot_within_lead()
        store.create_appointment("CLI Patient", "9876543210",
                                 "Dr. Ananya Rao", "Checkup", slot,
                                 slot + timedelta(minutes=30))
        store.close()
        from receptionist.cli import main as cli_main

        monkeypatch.setattr(sys, "argv",
                            ["cli", "--config", str(cfg), "reminders"])
        cli_main()
        out = capsys.readouterr().out
        assert "CLI Patient" in out
        assert "1 reminder(s) due" in out
        # Explicit --clinic-id (the branch) + slots for the same clinic.
        monkeypatch.setattr(
            sys, "argv", ["cli", "--config", str(cfg), "reminders",
                          "--clinic-id", "1"])
        cli_main()
        assert "1 reminder(s) due" in capsys.readouterr().out
    finally:
        _drop_db("clinic_step1_cli")


@pytest.mark.skipif(not pg_server_available(),
                    reason="no Postgres server at TEST_DATABASE_URL")
def test_pgstore_overlaps_direct():
    from tests.conftest import pg_fresh_db

    url = pg_fresh_db("clinic_step1_overlaps")
    try:
        store = PostgresStore(url, tz="Asia/Kolkata")
        store.ensure_schema()
        store.seed_default_clinic(Settings())
        slot = next_working_day(days_ahead=2)
        assert store._overlaps("Dr. Ananya Rao", slot,
                               slot + timedelta(minutes=30)) is False
        store.create_appointment("Overlap", "9000000001", "Dr. Ananya Rao",
                                 "Checkup", slot,
                                 slot + timedelta(minutes=30))
        assert store._overlaps("Dr. Ananya Rao", slot,
                               slot + timedelta(minutes=30)) is True
        assert store._overlaps("Dr. Vikram Shah", slot,
                               slot + timedelta(minutes=30)) is False
        store.close()
    finally:
        _drop_db("clinic_step1_overlaps")


# -- auth edge cases ---------------------------------------------------------------

def test_token_user_helpers():
    from receptionist.auth import TokenUser

    owner = TokenUser(id=1, email="o@test.clinic", role="owner", clinic_id=1)
    assert owner.is_owner() is True
    assert owner.role_enum is Role.OWNER
    rec = TokenUser(id=2, email="r@test.clinic", role="receptionist",
                    clinic_id=1)
    assert rec.is_owner() is False
    assert rec.role_enum is Role.RECEPTIONIST


def test_settings_load_without_a_config_file(tmp_path):
    missing = tmp_path / "nope.yaml"
    settings = Settings.load(missing)
    assert settings.clinic.name == "Sunrise Family Clinic"


def test_auth_role_enum_property_and_set_active_missing(tmp_path):
    from sqlalchemy import create_engine

    from receptionist.auth import AuthStore

    engine = create_engine(f"sqlite:///{tmp_path / 'auth.db'}")
    store = AuthStore(engine)
    store.ensure_schema()
    user = store.create_user("role@test.clinic", "Secret123!", "owner", 1)
    assert user.role_enum is Role.OWNER
    assert store.set_active(999999, False) is None


def test_deactivated_user_token_is_rejected(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, app = authed_client(settings, email="deact@test.clinic")
    user = app.state.auth_store.get_by_email("deact@test.clinic")
    token = create_access_token(user, app.state.jwt_secret)
    app.state.auth_store.set_active(user.id, False)
    assert client.get("/api/appointments",
                      headers={"Authorization": f"Bearer {token}"}
                      ).status_code == 401
    assert client.get("/auth/me",
                      headers={"Authorization": f"Bearer {token}"}
                      ).status_code == 401


def test_refresh_with_deactivated_account_is_401(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, app = authed_client(settings, email="ref2@test.clinic")
    user = app.state.auth_store.get_by_email("ref2@test.clinic")
    refresh = create_refresh_token(user, app.state.jwt_secret)
    app.state.auth_store.set_active(user.id, False)
    assert client.post("/auth/refresh",
                       json={"refresh_token": refresh}).status_code == 401
