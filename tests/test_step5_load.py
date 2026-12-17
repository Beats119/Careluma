"""Step 5: load tests — booking race at 50-way concurrency, sustained
API load with p50/p95 + error rate, per-clinic rate-limit isolation,
voice pipeline concurrency with mocked audio.

The HTTP tests run against a REAL uvicorn server subprocess on local
Postgres (not TestClient — 50 TestClients sharing one app deadlocked
on the test portal; a live server is also the honest load test).
They skip without a local server. The voice test runs on SQLite
stores in-process.
"""

from __future__ import annotations

import os
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from tests.conftest import (
    next_working_day,
    pg_drop_db,
    pg_fresh_db,
    pg_server_available,
)

PG = pytest.mark.skipif(not pg_server_available(),
                        reason="needs local Postgres "
                               "(scripts/local_postgres.sh)")
DB_NAME = "clinic_step5_load"
ROOT = Path(__file__).resolve().parent.parent
VENV_BIN = ROOT / ".venv" / "bin"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def _live_server(url: str, port: int):
    """Start uvicorn on ``port`` against ``url``; wait for /health;
    yield the base URL; stop the server on exit."""
    env = dict(os.environ)
    env["DATABASE_URL"] = url
    env["JWT_SECRET"] = "load-test-secret-not-for-production"
    # The sandbox sets HTTP(S)_PROXY/NO_PROXY (with bracketed IPv6
    # entries httpx cannot parse — its no_proxy handling raises
    # InvalidURL). The server and the test clients talk to
    # 127.0.0.1, so proxies are stripped here, not worked around.
    for key in list(env):
        if key.lower().endswith("_proxy") or key.lower() == "no_proxy":
            env.pop(key, None)
    proc = subprocess.Popen(
        [str(VENV_BIN / "uvicorn"), "receptionist.app:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                with httpx.Client(trust_env=False, timeout=2) as client:
                    response = client.get(base + "/health")
                if response.status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        else:
            raise RuntimeError("uvicorn did not become healthy")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def _login(base: str, email: str, clinic_id: int) -> dict:
    """Create a user directly in the DB, then log in over HTTP."""
    from sqlalchemy import create_engine

    from receptionist.auth import AuthStore

    # The server seeds the default clinic on startup; the auth store
    # shares the same database URL.
    url = os.environ["LOAD_TEST_DB_URL"]
    engine = create_engine(url)
    auth = AuthStore(engine)
    try:
        auth.create_user(email, "TestPass123!", "owner", clinic_id)
    except ValueError:
        pass  # already exists (re-run in the same database)
    with httpx.Client(trust_env=False, timeout=10) as _c:
        response = _c.post(base + "/auth/login", json={
            "email": email, "password": "TestPass123!"})
    response.raise_for_status()
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _booking_body(slot, phone="9876543210"):
    return {"patient_name": "Load Patient", "phone": phone,
            "doctor": "Dr. Ananya Rao", "reason": "Checkup",
            "start": slot.isoformat()}


@PG
def test_50_way_booking_race_exactly_one_wins():
    """50 concurrent attempts on one slot: exactly 1 wins (200),
    the other 49 get 409, and nothing gets a 5xx. The advisory lock
    (DV-5) is what makes this true."""
    url = pg_fresh_db(DB_NAME)
    os.environ["LOAD_TEST_DB_URL"] = url
    try:
        with _live_server(url, _free_port()) as base:
            headers = _login(base, "owner@load.clinic", 1)
            slot = next_working_day()
            body = _booking_body(slot)

            def _attempt(_i):
                with httpx.Client(trust_env=False, timeout=30) as client:
                    return client.post(base + "/api/appointments",
                                       json=body,
                                       headers=headers).status_code

            with ThreadPoolExecutor(max_workers=50) as pool:
                codes = list(pool.map(_attempt, range(50)))
        assert codes.count(200) == 1, codes
        assert codes.count(409) == 49, codes
        assert not any(code >= 500 for code in codes), codes
    finally:
        pg_drop_db(DB_NAME)


@PG
def test_sustained_api_load_p95_and_zero_errors():
    """200 requests across endpoints (reads + distinct-slot writes)
    from 20 threads: no 5xx, p95 under 5s on this VM. The numbers
    are machine-bound (see docs/load-test.md) — the assertion is
    that the load completes cleanly, not that it is fast."""
    url = pg_fresh_db(DB_NAME)
    os.environ["LOAD_TEST_DB_URL"] = url
    try:
        with _live_server(url, _free_port()) as base:
            headers = _login(base, "owner@load.clinic", 1)
            base_slot = next_working_day()

            def _one(i):
                from datetime import timedelta

                started = time.perf_counter()
                with httpx.Client(trust_env=False, timeout=30) as client:
                    if i % 4 == 0:
                        slot = base_slot + timedelta(minutes=30 * (i // 4))
                        code = client.post(
                            base + "/api/appointments",
                            json=_booking_body(slot,
                                               phone=f"900000{i:04d}"),
                            headers=headers).status_code
                    elif i % 4 == 1:
                        code = client.get(base + "/api/appointments",
                                          headers=headers).status_code
                    elif i % 4 == 2:
                        code = client.get(base + "/health").status_code
                    else:
                        code = client.get(base + "/api/calls",
                                          headers=headers).status_code
                return code, time.perf_counter() - started

            with ThreadPoolExecutor(max_workers=20) as pool:
                results = list(pool.map(_one, range(200)))
        codes = [code for code, _ in results]
        latencies = sorted(d for _, d in results)
        p50 = latencies[len(latencies) // 2]
        p95 = latencies[int(len(latencies) * 0.95)]
        assert not any(code >= 500 for code in codes), codes
        assert codes.count(409) == 0  # distinct slots: no conflicts
        # Machine-bound bar (measured 2026-11-14 on this shared
        # 1.5-CPU VM: p50 ~1.6s, p95 ~2.4s — see docs/load-test.md).
        # The assertion guards against a hang/regression, not
        # against the VM being slow: single-worker uvicorn + local
        # Postgres + 20-way concurrency on a shared CPU.
        assert p95 < 5.0, f"p95 {p95:.3f}s"
        # Recorded for docs/load-test.md (not asserted on absolute
        # speed — the VM is shared and slow).
        print(f"\nload: n=200 p50={p50 * 1000:.0f}ms "
              f"p95={p95 * 1000:.0f}ms max={latencies[-1] * 1000:.0f}ms")
    finally:
        pg_drop_db(DB_NAME)


@PG
def test_one_clinic_spike_does_not_starve_another():
    """Rate limits are keyed per clinic (DV-13): clinic A hammering
    past its 120/min budget gets 429s, while clinic B — same IP,
    different token — keeps getting 200s."""
    from receptionist.config import ClinicConfig, Doctor
    from receptionist.pgstore import PostgresStore

    url = pg_fresh_db(DB_NAME)
    os.environ["LOAD_TEST_DB_URL"] = url
    try:
        with _live_server(url, _free_port()) as base:
            store = PostgresStore(url)
            config_b = ClinicConfig(
                name="Second Clinic", phone="+91 90000 00001",
                address="2 Test Road", hours="Mon-Sat",
                consultation_fee="Rs. 500",
                doctors=[Doctor(name="Dr. Vikram Shah",
                                specialty="Pediatrician")],
                services=[], slot_minutes=30, work_start="09:00",
                work_end="19:00", working_days=[0, 1, 2, 3, 4, 5])
            clinic_b = store.create_clinic(config_b)
            headers_a = _login(base, "owner@a.clinic", 1)
            headers_b = _login(base, "owner@b.clinic", clinic_b.id)

            def _get(headers):
                with httpx.Client(trust_env=False, timeout=30) as client:
                    return client.get(base + "/api/appointments",
                                      headers=headers).status_code

            with ThreadPoolExecutor(max_workers=20) as pool:
                codes_a = list(pool.map(lambda _i: _get(headers_a),
                                        range(130)))
            assert 429 in codes_a, "clinic A never hit its rate limit"
            assert codes_a.count(200) >= 100  # most of the budget served
            codes_b = [_get(headers_b) for _ in range(5)]
            assert codes_b == [200] * 5, codes_b
    finally:
        pg_drop_db(DB_NAME)


def test_voice_pipeline_concurrency_five_simultaneous_calls(tmp_path):
    """5 simultaneous voice sessions (mock audio, stub adapters),
    each booking through the full turn flow: all 5 reach 'booked'
    with no cross-talk between sessions."""
    import asyncio as _asyncio

    from receptionist.adapters import StubLlm, StubStt, StubTts
    from receptionist.config import ClinicConfig, Doctor
    from receptionist.db import Store
    from receptionist.voice_pipeline import VoicePipeline

    def _one_call(i: int) -> str:
        store = Store(tmp_path / f"voice-load-{i}.db")
        clinic = ClinicConfig(
            name="Test Clinic", phone="+91 90000 00000",
            address="1 Test Road", hours="Mon-Sat",
            consultation_fee="Rs. 500",
            doctors=[Doctor(name="Dr. Ananya Rao", specialty="General")],
            services=[], slot_minutes=30, work_start="09:00",
            work_end="19:00", working_days=[0, 1, 2, 3, 4, 5])
        pipeline = VoicePipeline.for_call(
            clinic, store, StubLlm(), StubStt(), StubTts(),
            caller_phone=f"900000000{i}")
        pipeline.start()
        for utterance in ("book an appointment", "Riya Sharma", "fever",
                          "tomorrow at 10:30", "yes"):
            _asyncio.run(pipeline.handle_audio(utterance.encode()))
        return pipeline.finish()

    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes = list(pool.map(_one_call, range(5)))
    assert outcomes == ["booked"] * 5
