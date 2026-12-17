"""Step 5: backup / restore round-trip (scripts/backup.sh +
scripts/restore_verify.sh) against a throwaway Postgres database.

Skips without a local Postgres server or without pg_dump in the
repo .venv (both are needed to prove a real restore).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

from tests.conftest import (
    pg_drop_db,
    pg_fresh_db,
    pg_server_available,
)

ROOT = Path(__file__).resolve().parent.parent
PGSERVER_BIN = (ROOT / ".venv" / "lib" / "python3.12" / "site-packages"
                / "pgserver" / "pginstall" / "bin")
DB_NAME = "clinic_step5_backup"


def _pg_dump_available() -> bool:
    return (shutil.which("pg_dump") is not None
            or (PGSERVER_BIN / "pg_dump").exists())


@pytest.mark.skipif(
    not pg_server_available() or not _pg_dump_available(),
    reason="needs local Postgres + pg_dump (scripts/local_postgres.sh)")
def test_backup_and_restore_round_trip(tmp_path):
    """Seed a clinic + bookings, back up, restore into a throwaway
    DB, and verify row counts match the manifest and a booked
    appointment round-trips. The scripts print PASS/FAIL; this test
    asserts the same facts from the manifest + the live DB."""
    from receptionist.config import Settings
    from receptionist.pgstore import PostgresStore
    from receptionist.timeutil import now_in
    from tests.conftest import KOLKATA

    url = pg_fresh_db(DB_NAME)
    backup_dir = tmp_path / "backups"
    env = dict(os.environ)
    env["DATABASE_URL"] = url
    env["BACKUP_DIR"] = str(backup_dir)
    env["PATH"] = f"{PGSERVER_BIN}:{env['PATH']}"
    try:
        settings = Settings()
        settings.database.url = url
        store = PostgresStore(url)
        store.ensure_schema()
        clinic = store.seed_default_clinic(settings)
        scoped = store.for_clinic(clinic.id)
        start = now_in(KOLKATA) + timedelta(hours=12)
        scoped.create_appointment(
            "Riya Sharma", "9876543210", "Dr. Ananya Rao", "Fever",
            start, start + timedelta(minutes=30), actor="owner@test.clinic")
        scoped.create_appointment(
            "Aman Verma", "9876543211", "Dr. Vikram Shah", "Checkup",
            start + timedelta(hours=1),
            start + timedelta(hours=1, minutes=30),
            actor="owner@test.clinic")
        scoped.block_phone("9999999999", "test DND entry")
        scoped.register_template("appointment_reminder", "utility",
                                 "approved")
        live_counts = {
            "clinics": 1,
            "appointments_pg": 2,
            "dnd_blocklist": 1,
            "message_templates": 1,
        }

        backup = subprocess.run(
            ["bash", str(ROOT / "scripts" / "backup.sh")],
            env=env, capture_output=True, text=True, timeout=120,
            check=False)
        assert backup.returncode == 0, backup.stdout + backup.stderr
        dumps = sorted(backup_dir.glob("clinic-*.dump"))
        manifests = sorted(backup_dir.glob("clinic-*.manifest.json"))
        assert len(dumps) == 1 and len(manifests) == 1
        manifest = json.loads(manifests[0].read_text())
        assert manifest["dump_file"] == dumps[0].name
        assert manifest["row_counts"]["appointments_pg"] == 2
        assert manifest["row_counts"]["clinics"] == 1
        assert manifest["row_counts"]["dnd_blocklist"] == 1
        assert manifest["row_counts"]["message_templates"] == 1
        import hashlib

        digest = hashlib.sha256(dumps[0].read_bytes()).hexdigest()
        assert manifest["sha256"] == digest

        verify = subprocess.run(
            ["bash", str(ROOT / "scripts" / "restore_verify.sh"),
             str(dumps[0])],
            env=env, capture_output=True, text=True, timeout=180,
            check=False)
        assert verify.returncode == 0, verify.stdout + verify.stderr
        assert "restore_verify: PASS" in verify.stdout
        assert "appointments_pg rows 2 == manifest 2 OK" in verify.stdout
        assert "booked appointments 2 round-trip OK" in verify.stdout
        for table, count in live_counts.items():
            assert manifest["row_counts"][table] == count
    finally:
        pg_drop_db(DB_NAME)
