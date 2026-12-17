#!/usr/bin/env bash
# Nightly PostgreSQL backup (Step 5).
#
#   DATABASE_URL=postgresql+psycopg://... BACKUP_DIR=./backups \
#       scripts/backup.sh
#
# Writes one custom-format dump (pg_dump -Fc) plus a JSON manifest
# with per-table row counts and the dump's SHA-256, then prunes
# backups older than RETENTION_DAYS (default 30). Exit non-zero on
# any failure — a silent failed backup is worse than no backup.
#
# pg_dump/psql come from PATH, or from the pgserver wheel bundled
# with this repo's .venv (the local-dev Postgres). Production runs
# the same script against the VPS Postgres (pg_dump installed
# there). No credentials are ever written to the manifest — only
# counts and hashes.
#
# Schedule (do NOT create the cron here — the operator does):
#   0 2 * * *  cd /opt/clinic-voice-receptionist && \
#              DATABASE_URL=... BACKUP_DIR=/var/backups/clinic \
#              scripts/backup.sh >> /var/log/clinic-backup.log 2>&1
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$ROOT/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
DATABASE_URL="${DATABASE_URL:-}"

if [ -z "$DATABASE_URL" ]; then
  echo "backup: DATABASE_URL is not set." >&2
  exit 2
fi

# pg_dump wants a plain postgres:// URL, not SQLAlchemy's
# postgresql+psycopg:// form.
PG_URL="${DATABASE_URL/postgresql+psycopg:\/\//postgresql:\/\/}"

# Locate pg_dump: PATH first, then the pgserver wheel in .venv.
if ! command -v pg_dump >/dev/null 2>&1; then
  PGSERVER_BIN="$ROOT/.venv/lib/python3.12/site-packages/pgserver/pginstall/bin"
  if [ -x "$PGSERVER_BIN/pg_dump" ]; then
    export PATH="$PGSERVER_BIN:$PATH"
  fi
fi
command -v pg_dump >/dev/null 2>&1 || {
  echo "backup: pg_dump not found (install postgresql-client or use the repo .venv)." >&2
  exit 2
}
command -v psql >/dev/null 2>&1 || {
  echo "backup: psql not found (needed for the row-count manifest)." >&2
  exit 2
}

mkdir -p "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DUMP="$BACKUP_DIR/clinic-$STAMP.dump"
MANIFEST="$BACKUP_DIR/clinic-$STAMP.manifest.json"

echo "backup: dumping to $DUMP"
pg_dump "$PG_URL" -Fc -f "$DUMP"

TABLES="clinics users appointments_pg call_logs_pg audit_log billing_events whatsapp_optins dnd_blocklist message_templates"
COUNTS="{"
FIRST=1
for table in $TABLES; do
  count="$(psql "$PG_URL" -t -A -c "SELECT count(*) FROM $table;" 2>/dev/null || echo -1)"
  count="$(echo "$count" | tr -d '[:space:]')"
  if [ "$FIRST" -eq 1 ]; then FIRST=0; else COUNTS="$COUNTS,"; fi
  COUNTS="$COUNTS\"$table\":$count"
done
COUNTS="$COUNTS}"

SHA="$(sha256sum "$DUMP" | awk '{print $1}')"
SIZE="$(stat -c%s "$DUMP")"
cat > "$MANIFEST" <<EOF
{
  "timestamp_utc": "$STAMP",
  "database_url_host": "$(echo "$PG_URL" | sed -E 's#.*@([^/]+)/.*#\1#')",
  "dump_file": "$(basename "$DUMP")",
  "format": "pg_dump custom (-Fc)",
  "sha256": "$SHA",
  "size_bytes": $SIZE,
  "row_counts": $COUNTS
}
EOF

echo "backup: manifest $MANIFEST"
echo "backup: sha256 $SHA size $SIZE bytes rows $COUNTS"

# Retention pruning: dumps + manifests older than RETENTION_DAYS.
find "$BACKUP_DIR" -name 'clinic-*.dump' -mtime +"$RETENTION_DAYS" -print -delete
find "$BACKUP_DIR" -name 'clinic-*.manifest.json' -mtime +"$RETENTION_DAYS" -print -delete
echo "backup: done (retention ${RETENTION_DAYS}d)."
