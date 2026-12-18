"""Rate limiting (Step 1): slowapi, in-memory.

Limits are per-clinic + per-IP: an authenticated caller is keyed by
``clinic:<clinic_id>:<user_id>`` and an anonymous caller by IP, so
one clinic's traffic spike cannot starve another clinic, and one IP
cannot hammer the login endpoint.

In-memory is acceptable for a single-process deployment (the current
one). The production upgrade is Redis-backed limits — the limiter
key function and the limit values stay the same, only the storage
moves (slowapi supports a Redis storage URI). That is a Step 5
hardening item, not a Step 1 blocker.
"""

from __future__ import annotations

from fastapi import Request
from jose import JWTError, jwt
from slowapi import Limiter
from slowapi.util import get_remote_address


def rate_limit_key(request: Request) -> str:
    """Per-clinic + per-IP key.

    When the request carries a Bearer token, the ``clinic_id`` claim
    is read *unverified* (``get_unverified_claims``) purely to pick
    the rate-limit bucket — it is never trusted for auth; the auth
    dependency still verifies the signature. The IP is always part
    of the key, so a forged token can only pollute the bucket for its
    own IP, never another clinic's users. Anonymous callers are
    keyed by IP alone."""
    ip = get_remote_address(request)
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            claims = jwt.get_unverified_claims(auth[7:].strip())
            clinic_id = claims.get("clinic_id")
            if clinic_id is not None:
                return f"clinic:{clinic_id}:ip:{ip}"
        except JWTError:
            pass
    return f"ip:{ip}"


def make_limiter(redis_url: str | None = None) -> Limiter:
    """A fresh limiter per app instance (each has its own in-memory
    storage). A module-level singleton would share one bucket across
    every app in the process — including every test client — and
    exhaust it. One limiter per app is also what a multi-process
    deploy wants: each worker counts its own traffic until Redis
    backing lands (Step 5)."""
    # REDIS_URL set: limits hold across API replicas (architecture
    # v2 §5). Unset: in-memory, correct for a single instance.
    if redis_url:
        return Limiter(key_func=rate_limit_key, storage_uri=redis_url)
    return Limiter(key_func=rate_limit_key)


# Defaults: generous for the dashboard/API, tight for login (brute
# force is the threat there). Applied per-route in app.py.
API_LIMIT = "120/minute"
LOGIN_LIMIT = "10/minute"
# Plivo/Twilio webhooks: a clinic gets a handful of calls a minute
# at most; 30/minute per IP still leaves ample headroom and stops a
# forged-webhook flood from reaching the conversation engine.
WEBHOOK_LIMIT = "30/minute"
