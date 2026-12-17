"""Store factory: one place that decides SQLite vs Postgres.

- ``DATABASE_URL`` set (``settings.database.url``) -> Postgres, via
  :class:`receptionist.pgstore.PostgresStore`. The schema is ensured
  on startup (tables + RLS) and the default clinic from config.yaml
  is seeded if absent. A clear log line says which backend is live.
- ``DATABASE_URL`` unset -> the existing SQLite
  :class:`receptionist.db.Store`, so the demo still runs with zero
  accounts/keys. The startup log line says so explicitly.

Auth users always go through :class:`receptionist.auth.AuthStore`:
on Postgres they share the app database; on the SQLite fallback they
live in a small ``auth.db`` next to the clinic database file (same
directory, also gitignored). Either way there is no self-registration
— accounts are created by the operator (CLI ``create-user``).
"""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import create_engine

from .auth import AuthStore, get_jwt_secret
from .config import Settings
from .db import Store
from .pgstore import PostgresStore

logger = logging.getLogger(__name__)


def build_store(settings: Settings) -> Store | PostgresStore:
    """Appointment/call-log store for the default clinic."""
    if settings.database.url:
        store = PostgresStore(
            settings.database.url, tz=settings.clinic.timezone)
        store.ensure_schema()
        clinic = store.seed_default_clinic(settings)
        logger.info(
            "database_backend=postgres clinic=%s clinic_id=%s",
            clinic.name, clinic.id)
        return store
    store = Store(settings.database.path, tz=settings.clinic.timezone)
    logger.info(
        "database_backend=sqlite path=%s (set DATABASE_URL for Postgres)",
        settings.database.path)
    return store


def build_auth_store(settings: Settings) -> AuthStore:
    """User store for logins. Postgres: same database as the app.
    SQLite fallback: ``auth.db`` beside the clinic database."""
    if settings.database.url:
        engine = create_engine(settings.database.url, pool_pre_ping=True)
        store = AuthStore(engine)
        store.ensure_schema()
        return store
    auth_path = Path(settings.database.path).parent / "auth.db"
    auth_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{auth_path}")
    store = AuthStore(engine)
    store.ensure_schema()
    return store


def build_jwt_secret(settings: Settings) -> str:
    """Resolve the JWT secret (env via settings, else ephemeral)."""
    secret, ephemeral = get_jwt_secret(settings.auth.jwt_secret)
    if ephemeral:
        logger.warning(
            "auth_jwt_ephemeral: set JWT_SECRET so logins survive restarts.")
    return secret
