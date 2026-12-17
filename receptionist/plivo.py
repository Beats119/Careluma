"""Plivo telephony: webhook signature verification (V3), Plivo XML
responses, and tenant resolution by dialled number.

Signature V3 (Plivo docs, "Signature validation-V3", checked
2026-11-14): every Voice webhook carries ``X-Plivo-Signature-V3``,
``X-Plivo-Signature-Ma-V3`` and ``X-Plivo-Signature-V3-Nonce``.
The signed string is the full request URL (scheme, host, port,
query string) + all POST parameters sorted alphabetically by name
(Unix case-sensitive sort), each appended as ``name`` + ``value``,
+ the nonce. That string is HMAC-SHA256-signed with the Plivo Auth
Token and Base64-encoded. ``X-Plivo-Signature-V3`` uses the Auth
Token of the account/subaccount the number belongs to;
``X-Plivo-Signature-Ma-V3`` always uses the main account's token.
We accept either (the pilot clinic's number is on a subaccount, so
V3 is the expected one; Ma-V3 is the fallback for main-account
numbers). Comparison is constant-time. V1/V2 are not accepted.

Tenant resolution: ``To`` (the dialled number) -> the clinic whose
``plivo_number`` matches. An unknown number falls back to the
default clinic with a logged warning — a patient must still reach
a receptionist rather than a dead line — and the fallback is
auditable in the log. Note DV-9: routing picks the tenant's *store
scope*; the conversation still validates doctors/hours against
config.yaml, not per-tenant DB config (Step 3 work).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import logging
import re

from .log import mask_phone

logger = logging.getLogger(__name__)


def _digits(number: str | None) -> str:
    return re.sub(r"\D", "", number or "")


def numbers_match(stored: str | None, dialled: str | None) -> bool:
    """True when two numbers are the same line. Plivo sends E.164
    (``+919876543210``); the DB may store ``+91...``, ``91...`` or a
    bare 10-digit number. Comparing the last 10 digits covers the
    Indian-number case; shorter numbers must match in full."""
    a, b = _digits(stored), _digits(dialled)
    if not a or not b:
        return False
    if len(a) >= 10 and len(b) >= 10:
        return a[-10:] == b[-10:]
    return a == b


def sign_v3(auth_token: str, url: str, params: dict[str, str],
            nonce: str) -> str:
    """The V3 signature for a request, per the algorithm above.
    ``params`` are the POST form parameters (empty for GET — the
    query string is already part of ``url``)."""
    canonical = url + "".join(
        f"{key}{params[key]}" for key in sorted(params))
    canonical += nonce
    digest = hmac.new(auth_token.encode("utf-8"),
                      canonical.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_plivo_signature(auth_token: str | None, url: str,
                           params: dict[str, str], headers) -> bool:
    """Verify a Plivo Voice webhook. ``headers`` is a case-insensitive
    mapping (Starlette/FastAPI headers work). Returns True when:
    - no token is configured (nothing to verify against — the caller
      logs a warning and accepts; dev/demo mode only), or
    - the V3 nonce header is present and either the V3 or the Ma-V3
      signature matches the computed one.
    Anything else (missing headers, mismatch) is False. The caller
    turns False into HTTP 403."""
    if not auth_token:
        return True
    signature = headers.get("x-plivo-signature-v3", "")
    ma_signature = headers.get("x-plivo-signature-ma-v3", "")
    nonce = headers.get("x-plivo-signature-v3-nonce", "")
    if not nonce or (not signature and not ma_signature):
        return False
    expected = sign_v3(auth_token, url, params, nonce)
    for candidate in (signature, ma_signature):
        if candidate and hmac.compare_digest(candidate, expected):
            return True
    return False


def resolve_tenant(store, to_number: str | None,
                   default_clinic_id: int) -> int:
    """Clinic id for the dialled number. Postgres: look the number
    up on the clinics table; SQLite fallback: only the default clinic
    exists. Unknown number -> default clinic + a warning log (the
    call is still answered; see module docstring)."""
    if not to_number:
        logger.warning("plivo_unknown_number to=%s fallback_clinic=%s",
                       "missing", default_clinic_id)
        return default_clinic_id
    clinic_id = None
    if hasattr(store, "get_clinic_by_plivo_number"):
        clinic_id = store.get_clinic_by_plivo_number(to_number)
    if clinic_id is None:
        logger.warning(
            "plivo_unknown_number to=%s fallback_clinic=%s",
            mask_phone(to_number), default_clinic_id)
        return default_clinic_id
    logger.info("plivo_tenant_resolved clinic_id=%s", clinic_id)
    return clinic_id


def plivo_answer_xml(greeting: str, stream_url: str,
                     callback_url: str | None = None) -> str:
    """Plivo XML for an incoming call: speak the greeting, then open
    a bidirectional media stream to the voice pipeline. ``stream_url``
    is the wss:// URL of ``/plivo/stream``; ``callback_url`` (the
    hangup/status callback) is optional. Content type is 8 kHz
    linear PCM — the telephony standard Plivo streams."""
    safe_greeting = html.escape(greeting)
    safe_stream = html.escape(stream_url, quote=True)
    callback = (f' callbackUrl="{html.escape(callback_url, quote=True)}"'
                if callback_url else "")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"<Speak>{safe_greeting}</Speak>"
        f'<Stream streamUrl="{safe_stream}"{callback} '
        'contentType="audio/x-l16;rate=8000" '
        'bidirectional="true" audioTrack="both_tracks" />'
        "</Response>"
    )


def plivo_refusal_xml(message: str) -> str:
    """Plivo XML for a refused call (Step 4 gating): speak the
    refusal, then hang up. Used when the dialled clinic's
    subscription does not cover service."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"<Speak>{html.escape(message)}</Speak>"
        "<Hangup/>"
        "</Response>"
    )


def plivo_hangup_xml() -> str:
    """Plivo XML that ends the call (used when the conversation
    reaches DONE while the caller is still on the line)."""
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            "<Response><Hangup/></Response>")


def plivo_empty_xml() -> str:
    """An empty <Response/> — the acknowledgement for a status or
    hangup callback that needs no further action."""
    return '<?xml version="1.0" encoding="UTF-8"?><Response/>'
