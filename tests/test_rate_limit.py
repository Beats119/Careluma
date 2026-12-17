"""Rate limiting: login is throttled, and the key is per-clinic + IP.

The login limit is 10/minute per IP. Eleven rapid failed logins
against one fresh app must end in a 429 — the first ten are plain
401s. The API limit (120/minute) is covered by the same key function
unit test, not by firing 121 requests.
"""

from __future__ import annotations

from fastapi import Request

from receptionist.config import Settings
from receptionist.ratelimit import rate_limit_key
from tests.conftest import authed_client


def test_login_rate_limit_returns_429(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, _ = authed_client(settings)
    statuses = []
    for _ in range(11):
        response = client.post("/auth/login", json={
            "email": "nobody@test.clinic", "password": "whatever"})
        statuses.append(response.status_code)
    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429
    assert "rate limit" in client.post("/auth/login", json={
        "email": "nobody@test.clinic", "password": "whatever"}).json()["error"]


def test_rate_limit_key_uses_clinic_and_ip():
    from datetime import timedelta

    from receptionist.auth import create_token

    token = create_token(
        {"sub": "7", "email": "a@test.clinic", "role": "owner",
         "clinic_id": 42}, "secret", timedelta(minutes=15), "access")
    scope = {"type": "http", "headers": [
        (b"authorization", f"Bearer {token}".encode()),
        (b"x-forwarded-for", b"203.0.113.9")],
        "client": ("203.0.113.9", 1234)}
    request = Request(scope)
    assert rate_limit_key(request) == "clinic:42:ip:203.0.113.9"
    # No token -> IP only. A garbage token -> IP only.
    scope2 = {"type": "http", "headers": [],
              "client": ("203.0.113.9", 1234)}
    assert rate_limit_key(Request(scope2)) == "ip:203.0.113.9"
    scope3 = {"type": "http", "headers": [
        (b"authorization", b"Bearer garbage")],
        "client": ("203.0.113.9", 1234)}
    assert rate_limit_key(Request(scope3)) == "ip:203.0.113.9"
