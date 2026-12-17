"""Sentry error reporting (Step 5, open-source ``sentry-sdk``).

Env-gated: with no ``SENTRY_DSN`` Sentry is never initialised and
the app behaves exactly as before — error reporting must never be a
deployment blocker, and it must never crash the app. With a DSN,
``sentry_sdk.init`` runs once at startup (``create_app``).

PII scrubbing is the point of this module, not an afterthought:
before any event leaves the process, :func:`scrub_event` masks every
phone-like digit run (10+ digits -> only the last 4 survive) in the
event message, exception values, breadcrumbs and extra data, and
drops request bodies / user PII fields outright. A phone number must
never reach Sentry — the same rule as the logs (see
:mod:`receptionist.log`), enforced here a second time because SDKs
capture more than logs do.
"""

from __future__ import annotations

import logging

from .log import mask_text

logger = logging.getLogger(__name__)

# Keys that must never be sent to Sentry, whatever their value.
_DROP_KEYS = {"password", "access_token", "refresh_token", "authorization",
              "phone", "caller_phone", "api_key", "secret", "token"}


def _scrub_value(value):
    """Recursively mask phone-like digit runs in strings; drop
    sensitive keys from dicts; leave everything else alone."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {k: ("[redacted]" if k.lower() in _DROP_KEYS
                    else _scrub_value(v))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub_value(v) for v in value]
    return value


def scrub_event(event: dict, _hint=None) -> dict | None:
    """``before_send`` hook for Sentry: mask PII in-place and return
    the event. Returns the event unchanged in shape — never None —
    so scrubbing can never silently drop an error report."""
    try:
        if event.get("message"):
            event["message"] = mask_text(str(event["message"]))
        for exc in (event.get("exception") or {}).get("values") or []:
            if exc.get("value"):
                exc["value"] = mask_text(str(exc["value"]))
        for crumb in (event.get("breadcrumbs") or {}).get("values") or []:
            if crumb.get("message"):
                crumb["message"] = mask_text(str(crumb["message"]))
            if crumb.get("data"):
                crumb["data"] = _scrub_value(crumb["data"])
        if event.get("extra"):
            event["extra"] = _scrub_value(event["extra"])
        request = event.get("request")
        if isinstance(request, dict):
            # Request bodies may carry patient data; headers may
            # carry tokens. Keep only the URL + method.
            event["request"] = {
                k: request[k] for k in ("url", "method")
                if k in request}
        user = event.get("user")
        if isinstance(user, dict):
            event["user"] = {"id": user.get("id")} if user.get("id") else {}
    except Exception:  # scrubbing must never drop the event
        logger.debug("sentry_scrub_failed", exc_info=True)
    return event


def init_sentry(dsn: str | None, environment: str = "development") -> bool:
    """Initialise Sentry when a DSN is configured. Returns True when
    Sentry is active, False when disabled (no DSN). Never raises:
    a broken DSN must not take the app down at startup."""
    if not dsn:
        logger.info("sentry_disabled: no SENTRY_DSN configured.")
        return False
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=dsn, environment=environment, before_send=scrub_event,
            # No PII from the SDK itself: user data and request
            # bodies are scrubbed above, and the SDK is told not to
            # attach them in the first place.
            send_default_pii=False,
            traces_sample_rate=0.0)
        logger.info("sentry_enabled environment=%s", environment)
        return True
    except Exception as exc:  # noqa: BLE001 - Sentry is optional
        logger.warning("sentry_init_failed error=%s — continuing "
                       "without error reporting.", exc)
        return False
