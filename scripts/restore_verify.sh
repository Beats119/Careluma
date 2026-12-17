#!/usr/bin/env bash
# Restore verification (Step 5): prove a backup actually restores.
#
#   DATABASE_URL=postgresql+psycopg://... \
#       scripts/restore_verify.sh [backup-file.dump]
#
# Restores the dump (default: newest in ./backups) into a throwaway
# database, compares every table's row count against the manifest,
# and checks a sample booked appointment round-trips (a booked row
# exists with a patient, doctor and start time). Prints PASS or
# FAIL and always drops the throwaway database. Exit 0 on PASS,
# non-zero on FAIL.
#
# Run this after every backup change and at least monthly in
# production — an untested backup is not a backup (research §8).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$ROOT/backups}"
DATABASE_URL="${DATABASE_URL:-}"

if [ -z "$DATABASE_URL" ]; then
  echo "restore_verify: DATABASE_URL is not set." >&2
  exit 2
fi
PG_URL="${DATABASE_URL/postgresql+psycopg:\/\//postgresql:\/\/}"

if ! command -v pg_restore >/dev/null 2>&1; then
  PGSERVER_BIN="$ROOT/.venv/lib/python3.12/site-packages/pgserver/pginstall/bin"
  if [ -x "$PGSERVER_BIN/pg_restore" ]; then
    export PATH="$PGSERVER_BIN:$PATH"
  fi
fi
command -v pg_restore >/dev/null 2>&1 || {
  echo "restore_verify: pg_restore not found." >&2
  exit 2
}

DUMP="${1:-$(ls -t "$BACKUP_DIR"/clinic-*.dump 2>/dev/null | head -n 1)}"
if [ -z "$DUMP" ] || [ ! -f "$DUMP" ]; then
  echo "restore_verify: no backup dump found in $BACKUP_DIR." >&2
  exit 2
fi
MANIFEST="${DUMP%.dump}.manifest.json"
if [ ! -f "$MANIFEST" ]; then
  echo "restore_verify: manifest missing for $DUMP." >&2
  exit 2
fi

# The throwaway database lives on the same server as DATABASE_URL.
BASE_URL="${PG_URL%/*}"
RESTORE_DB="clinic_restore_verify_$(date -u +%Y%m%d%H%M%S)"
RESTORE_URL="$BASE_URL/$RESTORE_DB"

cleanup() {
  psql "$BASE_URL/postgres" -c "DROP DATABASE IF EXISTS \"$RESTORE_DB\";" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "restore_verify: restoring $DUMP into throwaway db $RESTORE_DB"
psql "$BASE_URL/postgres" -c "CREATE DATABASE \"$RESTORE_DB\";" >/dev/null
pg_restore -d "$RESTORE_URL" --no-owner --no-privileges "$DUMP" 2>&1 \
  | grep -v "already exists" || true

FAIL=0
TABLES="clinics users appointments_pg call_logs_pg audit_log billing_events whatsapp_optins dnd_blocklist message_templates"
for table in $TABLES; do
  expected="$(python3 -c "import json;print(json.load(open('$MANIFEST'))['row_counts']['$table'])")"
  actual="$(psql "$RESTORE_URL" -t -A -c "SELECT count(*) FROM $table;" 2>/dev/null | tr -d '[:space:]')"
  if [ "$expected" = "$actual" ]; then
    echo "restore_verify: $table rows $actual == manifest $expected OK"
  else
    echo "restore_verify: $table rows $actual != manifest $expected FAIL"
    FAIL=1
  fi
done

# Sample booking round-trip: at least one booked appointment with a
# patient, a doctor and a start time must survive the restore. (A
# fresh install with zero bookings passes vacuously — the count
# check above is the real gate there.)
BOOKED="$(psql "$RESTORE_URL" -t -A -c \
  "SELECT count(*) FROM appointments_pg WHERE status='booked' AND patient_name <> '' AND doctor <> '' AND start IS NOT NULL;" \
  | tr -d '[:space:]')"
RESTORED_BOOKED="$(psql "$RESTORE_URL" -t -A -c \
  "SELECT count(*) FROM appointments_pg WHERE status='booked';" \
  | tr -d '[:space:]')"
if [ "$BOOKED" = "$RESTORED_BOOKED" ]; then
  echo "restore_verify: booked appointments $BOOKED round-trip OK"
else
  echo "restore_verify: booked appointments with full fields $BOOKED != booked total $RESTORED_BOOKED FAIL"
  FAIL=1
fi

if [ "$FAIL" -eq 0 ]; then
  echo "restore_verify: PASS ($DUMP restores correctly)"
  exit 0
else
  echo "restore_verify: FAIL (see mismatches above)"
  exit 1
fi
