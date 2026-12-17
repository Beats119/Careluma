#!/usr/bin/env bash
# Local Postgres for development/tests, from the pip-installable
# pgserver wheel (PostgreSQL 16.2). No Docker, no apt needed.
#
# Postgres refuses to run as root, so the server runs as the
# unprivileged `pgserver` user (uid 1000, created with the image).
# Data lives in .pgdata/ (gitignored) and the server listens on
# 127.0.0.1:54399 (a non-standard port, so it never clashes with a
# system Postgres).
#
#   scripts/local_postgres.sh start | stop | status | restart
#
# Tests use TEST_DATABASE_URL, defaulting to:
#   postgresql+psycopg://postgres@127.0.0.1:54399/postgres
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV_BIN="$ROOT/.venv/lib/python3.12/site-packages/pgserver/pginstall/bin"
PGDATA="$ROOT/.pgdata"
PORT=54399

case "${1:-status}" in
  start)
    if "$VENV_BIN/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
      echo "Postgres already running (port $PORT)."
      exit 0
    fi
    if [ ! -f "$PGDATA/PG_VERSION" ]; then
      mkdir -p "$PGDATA"
      chown pgserver "$PGDATA"
      su pgserver -s /bin/bash -c "\"$VENV_BIN/initdb\" -D \"$PGDATA\" --auth=trust --encoding=utf8 -U postgres"
    fi
    su pgserver -s /bin/bash -c "\"$VENV_BIN/pg_ctl\" -D \"$PGDATA\" -o \"-p $PORT -k /tmp -h 127.0.0.1\" -l \"$PGDATA/logfile\" start"
    echo "Postgres 16.2 listening on 127.0.0.1:$PORT (data: $PGDATA)"
    ;;
  stop)
    su pgserver -s /bin/bash -c "\"$VENV_BIN/pg_ctl\" -D \"$PGDATA\" stop" || true
    ;;
  status)
    "$VENV_BIN/pg_ctl" -D "$PGDATA" status || true
    ;;
  restart)
    "$0" stop || true
    "$0" start
    ;;
  *)
    echo "usage: $0 start|stop|status|restart" >&2
    exit 2
    ;;
esac
