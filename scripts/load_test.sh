#!/usr/bin/env bash
# Locust load-test runner (Step 5).
#
#   scripts/load_test.sh [race|sustained]
#
# Starts the API on local Postgres (stub adapters, demo clinic) on
# port 8123, creates a load-test login, runs Locust headless, and
# prints the summary (requests, failures, p50/p95). The server is
# stopped afterwards; the Locust stats CSV is left in
# ./load-test-results/ for docs/load-test.md.
#
# Defaults: race mode, 50 users (the 50-way booking race), spawn
# rate 10/s. Sustained mode: 20 users, 60s, mixed load.
# Override with LOAD_USERS / LOAD_SPAWN_RATE / LOAD_RUN_TIME.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

MODE="${1:-race}"
PORT=8123
RESULTS="$ROOT/load-test-results"
mkdir -p "$RESULTS"

export DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://postgres@127.0.0.1:54399/postgres}"
export JWT_SECRET="${JWT_SECRET:-load-test-secret-not-for-production}"
export LOAD_HOST="http://127.0.0.1:$PORT"
export LOAD_EMAIL="load@test.clinic"
export LOAD_PASSWORD="LoadPass123!"
# A fresh race slot per run (a Monday in 2030, so a previous run's
# winner cannot turn this run into all-409s).
export LOAD_RACE_SLOT="$("$ROOT/.venv/bin/python" -c "
import random
from datetime import date, timedelta
d = date(2030, 1, 7) + timedelta(weeks=random.randint(0, 52))
print(d.isoformat() + 'T10:30:00+05:30')")"

# The load-test database must exist and be seeded. The API seeds
# the default clinic on startup; the login is created idempotently.
"$ROOT/.venv/bin/python" -m receptionist.cli create-user \
  --email "$LOAD_EMAIL" --role owner --password "$LOAD_PASSWORD" \
  >/dev/null 2>&1 || true

# Mint one Bearer token for the load users (they share one clinic
# and one IP, so logging in per user would hit the 10/min login
# limit before the scenario starts — and auth is not what a load
# test measures). Test-only secret; never use in production.
export LOAD_TOKEN="$("$ROOT/.venv/bin/python" - <<'PYEOF'
import os
from receptionist.auth import AuthStore, create_access_token
from sqlalchemy import create_engine

engine = create_engine(os.environ["DATABASE_URL"])
auth = AuthStore(engine)
user = auth.get_by_email(os.environ["LOAD_EMAIL"])
print(create_access_token(user, os.environ["JWT_SECRET"]))
PYEOF
)"

"$ROOT/.venv/bin/uvicorn" receptionist.app:app --host 127.0.0.1 \
  --port "$PORT" >/tmp/load-test-server.log 2>&1 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

if [ "$MODE" = "race" ]; then
  USERS="${LOAD_USERS:-50}"
  SPAWN_RATE="${LOAD_SPAWN_RATE:-10}"
  RUN_TIME="${LOAD_RUN_TIME:-30s}"
  USER_CLASS="BookingRaceUser"
else
  USERS="${LOAD_USERS:-20}"
  SPAWN_RATE="${LOAD_SPAWN_RATE:-5}"
  RUN_TIME="${LOAD_RUN_TIME:-60s}"
  USER_CLASS="SustainedUser"
fi

"$ROOT/.venv/bin/locust" -f scripts/locustfile.py \
  --headless -u "$USERS" -r "$SPAWN_RATE" --run-time "$RUN_TIME" \
  --host "$LOAD_HOST" --csv "$RESULTS/$MODE" \
  --only-summary "$USER_CLASS" 2>&1 | tee "$RESULTS/$MODE-summary.txt"
echo "load-test: results in $RESULTS/"
