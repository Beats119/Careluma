"""Provision a Postgres database for production use (operator run).

Creates the schema (same DDL as the Alembic migration), the
restricted ``receptionist_app`` role the API connects as, and the
default clinic from config.yaml. Run once per install, as the DB
owner (e.g. the ``postgres`` superuser), with secrets from the
environment — never on the command line or in git:

    DATABASE_URL=postgresql+psycopg://postgres@db:5432/clinic \\
    APP_DB_PASSWORD='...' \\
    python -m scripts.provision_postgres

The API itself must then connect with the restricted role:
    DATABASE_URL=postgresql+psycopg://receptionist_app:'...'@db:5432/clinic
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from receptionist.config import Settings, default_config_path
from receptionist.log import setup_logging
from receptionist.models import create_app_role
from receptionist.pgstore import PostgresStore


def main() -> None:
    setup_logging()
    settings = Settings.load(default_config_path())
    url = os.getenv("DATABASE_URL", "").strip()
    password = os.getenv("APP_DB_PASSWORD", "").strip()
    if not url:
        print("error: DATABASE_URL is not set.", file=sys.stderr)
        raise SystemExit(2)
    if not password:
        print("error: APP_DB_PASSWORD is not set — the restricted app "
              "role needs a password from the environment.",
              file=sys.stderr)
        raise SystemExit(2)
    store = PostgresStore(url, tz=settings.clinic.timezone)
    store.ensure_schema()
    with store.engine.begin() as conn:
        create_app_role(conn, "receptionist_app", password)
    clinic = store.seed_default_clinic(settings)
    print(f"Provisioned: schema + RLS ready, role 'receptionist_app' "
          f"created, default clinic {clinic.name!r} (id={clinic.id}).")
    print("Next: create an owner login with:")
    print("  DATABASE_URL=<owner url> python -m receptionist.cli create-user "
          "--email owner@clinic.in --role owner")
    store.close()


if __name__ == "__main__":
    main()
