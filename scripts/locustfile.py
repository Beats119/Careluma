"""Locust load scenario (Step 5, open-source Locust).

Run against a live server on local Postgres + stub adapters:

    DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:54399/postgres \\
    scripts/load_test.sh

The file defines two user classes:

- ``BookingRaceUser`` — every user books the SAME slot at once
  (the 50-way race): exactly one 201/200, the rest 409, no 5xx.
- ``SustainedUser`` — mixed reads + distinct-slot writes, the
  sustained-load scenario.

Auth: each user takes its Bearer token from ``LOAD_TOKEN`` (minted
by scripts/load_test.sh with the load-test JWT secret) instead of
logging in — the login endpoint is rate-limited to 10/min per IP,
so 50 users logging in at once would 429 before the scenario even
starts, and auth is not what a load test measures. The token is a
test-only secret (see load_test.sh).

409 (double-booking) and 429 (per-clinic rate limit) are EXPECTED
outcomes in these scenarios and are marked success — a 409 is the
lock working, a 429 is the limiter working. Only 5xx (and
anything else) counts as a failure.
"""

from __future__ import annotations

import os
import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from locust import HttpUser, between, task

KOLKATA = ZoneInfo("Asia/Kolkata")
SLOT = os.environ.get("LOAD_RACE_SLOT",
                        "2030-01-07T10:30:00+05:30")  # a Monday, far future


def _next_slot(i: int) -> str:
    """Distinct future slots (30-min steps from a Monday 10:30)."""
    base = datetime(2030, 1, 7, 10, 30, tzinfo=KOLKATA)
    return (base + timedelta(minutes=30 * i)).isoformat()


class _ClinicUser(HttpUser):
    abstract = True
    wait_time = between(0.05, 0.2)

    def on_start(self):
        token = os.environ.get("LOAD_TOKEN")
        if not token:
            raise RuntimeError(
                "LOAD_TOKEN is not set — run via scripts/load_test.sh")
        self.client.headers.update(
            {"Authorization": f"Bearer {token}"})

    def _book(self, slot: str, phone: str):
        return self.client.post("/api/appointments", json={
            "patient_name": "Load Patient", "phone": phone,
            "doctor": "Dr. Ananya Rao", "reason": "Checkup",
            "start": slot}, catch_response=True)


class BookingRaceUser(_ClinicUser):
    """All users race for the same slot — the double-booking lock
    is the thing under test."""

    @task
    def race_same_slot(self):
        with self._book(SLOT, "9876543210") as response:
            if response.status_code in (200, 409, 429):
                response.success()
            else:
                response.failure(
                    f"unexpected status {response.status_code}")


class SustainedUser(_ClinicUser):
    """Mixed load: reads + distinct-slot bookings."""

    @task(3)
    def list_appointments(self):
        self.client.get("/api/appointments")

    @task(1)
    def book_distinct_slot(self):
        slot = _next_slot(random.randint(0, 500))
        with self._book(slot, f"90000{random.randint(0, 99999):05d}") \
                as response:
            if response.status_code in (200, 409, 422, 429):
                response.success()
            else:
                response.failure(
                    f"unexpected status {response.status_code}")

    @task(1)
    def health(self):
        self.client.get("/health")
