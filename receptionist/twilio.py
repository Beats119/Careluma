"""Twilio webhook signature verification (US/UK telephony path).

Twilio signs every webhook with ``X-Twilio-Signature``: HMAC-SHA1,
keyed with the account Auth Token, over the full request URL
followed by each POST parameter appended as ``name`` + ``value``
in alphabetical (case-sensitive) name order, Base64-encoded.
This mirrors the Plivo V3 verifier in :mod:`receptionist.plivo`:
with no token configured there is nothing to verify against, so
the webhook is accepted and the caller logs a loud warning
(dev/demo mode only); with a token, a missing or mismatched
signature is refused. Comparison is constant-time.

Form-encoded voice webhooks only: Twilio's ``bodySHA256`` query
parameter scheme for JSON bodies is not used by this product and
is not implemented here.
"""

from __future__ import annotations

import base64
import hashlib
import hmac


def sign_twilio(auth_token: str, url: str, params: dict[str, str]) -> str:
    """The X-Twilio-Signature for a request, per the algorithm
    above. ``params`` are the POST form parameters."""
    canonical = url + "".join(
        f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(auth_token.encode("utf-8"),
                      canonical.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_twilio_signature(auth_token: str | None, url: str,
                            params: dict[str, str], headers) -> bool:
    """Verify a Twilio webhook. ``headers`` is a case-insensitive
    mapping (Starlette/FastAPI headers work). True when no token is
    configured (dev/demo) or the signature matches; False on a
    missing/mismatched signature. The caller turns False into 403."""
    if not auth_token:
        return True
    signature = headers.get("x-twilio-signature", "")
    if not signature:
        return False
    expected = sign_twilio(auth_token, url, params)
    return hmac.compare_digest(signature, expected)
