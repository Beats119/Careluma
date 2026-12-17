"""Razorpay subscription billing (Step 4).

The offer (pricing A, the current offer — see the landing page and
``docs/decisions.md`` DV-30): **₹5,000/month per clinic + a ₹15,000
one-time setup fee**. The setup fee is a one-time charge collected at
onboarding (a Razorpay Payment Link / invoice), not part of the
recurring plan; the recurring plan below is the ₹5,000/month
subscription only. Fees (research report §6, plan figures — re-check
before budgeting): 2% domestic gateway fee + 0.99% subscription fee
on card recurring (≈2.99% total) + 18% GST on the fees; UPI AutoPay /
e-mandate for recurring; RBI auto-debit cap ₹15,000 without
re-authentication (the ₹5,000 charge is inside the cap).

Rules that matter:

- Subscription state lives on the ``clinics`` table
  (``subscription_status`` / ``subscription_active`` / period end /
  past-due + grace dates) and is mutated **only** by verified
  Razorpay webhooks (``apply_webhook_event``) or by the subscribe
  flow recording the subscription Razorpay itself created. The
  settings API never accepts a client-supplied status — a PATCH
  carrying ``subscription_active`` is ignored.
- Webhooks are verified with HMAC-SHA256 over the raw body
  (``X-Razorpay-Signature``) and deduplicated on Razorpay's event id
  (stored in ``billing_events``); a replayed event is acknowledged
  but applies nothing twice. With no webhook secret configured the
  endpoint fails closed (503) — an unverified billing webhook is
  never accepted, not even in demo mode.
- Dunning: a failed payment moves the clinic to ``past_due`` with a
  **7-day grace window** (``GRACE_DAYS``). Inside the window the
  service keeps running; past the window (or cancelled / expired /
  never subscribed) the service paths refuse politely (see
  :func:`is_service_allowed`). The grace length is a product choice,
  documented here so Step 5 can tune it: 7 days is long enough for a
  clinic to fix a failed UPI mandate, short enough that a
  non-paying clinic is not served indefinitely.
- Demo mode: ``BILLING_ENFORCED`` defaults to False, so the seeded
  local/demo clinic runs ungated with zero keys. Production sets
  ``BILLING_ENFORCED=true``; only then does gating bite.
- No real Razorpay account exists yet: everything here is verified
  against mocked webhook payloads and a fake SDK client. A live
  account, a real plan id and real webhook deliveries are still
  untested (see README "Still untested live").

SDK choice: the official ``razorpay`` Python SDK (2.0.1) — it
installed cleanly, and its ``Client`` wraps the same REST calls we
would otherwise hand-roll over httpx. The wrapper below takes an
injectable client so tests never touch the network.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

logger = logging.getLogger(__name__)

# -- the offer ------------------------------------------------------------
PLAN_NAME = "Clinic Receptionist — Monthly"
PLAN_AMOUNT_PAISE = 500_000  # ₹5,000 / month
PLAN_CURRENCY = "INR"
PLAN_INTERVAL = "monthly"
PLAN_INTERVAL_COUNT = 1
SETUP_FEE_PAISE = 1_500_000  # ₹15,000 one-time setup (separate charge)
# How many billing cycles a subscription runs before Razorpay ends
# it: 120 months = 10 years, i.e. effectively until cancelled.
SUBSCRIPTION_TOTAL_COUNT = 120
# Dunning grace window after a failed payment (see module docstring).
GRACE_DAYS = 7

SUBSCRIPTION_STATUSES = (
    "not_configured", "created", "active", "past_due", "cancelled",
    "expired",
)

# Razorpay event -> new stored status (None = the event carries no
# status change; it is still recorded as a billing event). A
# payment failure only moves a clinic that has (or had) a
# subscription into past-due; a failure for an unknown subscription
# is recorded and ignored.
_EVENT_TO_STATUS: dict[str, str] = {
    "subscription.activated": "active",
    "subscription.charged": "active",
    "subscription.cancelled": "cancelled",
    "subscription.completed": "expired",
    "subscription.paused": "cancelled",
    "payment.failed": "past_due",
}


class NotConfiguredError(RuntimeError):
    """Razorpay is not configured (keys unset). Billing calls fail
    closed with this — never with a fake success."""


class BillingError(RuntimeError):
    """Razorpay answered, or the payload was unusable."""


def verify_webhook_signature(raw_body: bytes, signature: str | None,
                             secret: str | None) -> bool:
    """Verify a Razorpay webhook: ``X-Razorpay-Signature`` is the
    hex HMAC-SHA256 of the raw request body, keyed with the webhook
    secret. False when the secret is unset, the signature is
    missing, or the digest does not match (constant-time compare).
    Razorpay's own SDK does the same computation; this copy exists
    so the check is testable without the SDK and so the endpoint
    never depends on SDK internals."""
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body,
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def transition_status(current: str, event_type: str) -> str | None:
    """The stored status after ``event_type``, or None when the
    event carries no status change (``payment.captured`` only
    confirms money moved). Unknown events return None too — they
    are recorded, never applied blindly. A ``payment.failed`` for a
    clinic that never had a subscription leaves it
    ``not_configured`` (the caller checks that before applying)."""
    if event_type == "payment.failed" and current in (
            "not_configured", "cancelled", "expired"):
        return None
    return _EVENT_TO_STATUS.get(event_type)


@dataclass
class SubscriptionState:
    """One clinic's billing state, as the gating decision sees it."""

    status: str = "not_configured"
    active: bool = False
    subscription_id: str | None = None
    current_period_end: datetime | None = None
    past_due_since: datetime | None = None
    grace_until: datetime | None = None

    @property
    def in_grace(self) -> bool:
        """Inside the dunning grace window right now."""
        if self.status != "past_due" or self.grace_until is None:
            return False
        return datetime.now(UTC) <= self.grace_until


def is_service_allowed(state: SubscriptionState, enforced: bool,
                       now: datetime | None = None) -> bool:
    """The gating decision. Demo mode (``enforced=False``) always
    allows — that is what keeps the scripted demo working with zero
    keys. When enforced: ``active`` is allowed; ``past_due`` is
    allowed only inside its grace window; everything else
    (``not_configured``, ``created`` awaiting first payment,
    ``cancelled``, ``expired``, past-due beyond grace) is refused."""
    if not enforced:
        return True
    if state.status == "active":
        return True
    if state.status == "past_due" and state.grace_until is not None:
        return (now or datetime.now(UTC)) <= state.grace_until
    return False


def gated_refusal_message(clinic_name: str) -> str:
    """The polite refusal a patient hears / an API caller reads when
    a clinic's subscription does not cover service. It names the
    remedy (renew) and never exposes internal billing detail."""
    return (
        f"We're sorry — {clinic_name}'s subscription is currently "
        "inactive, so bookings are paused. Please contact the clinic "
        "to renew its subscription, and try again later."
    )


# -- Razorpay client ------------------------------------------------------

class RazorpayClient:
    """Thin wrapper over the official ``razorpay`` SDK client.

    ``_client`` is injectable (a fake with ``.plan`` / ``.subscription``
    namespaces) so tests and the demo never touch Razorpay's network.
    All money is in paise; all ids come back from Razorpay — nothing
    here invents a subscription id."""

    def __init__(self, key_id: str | None, key_secret: str | None,
                 plan_id: str | None = None, _client=None):
        if not key_id or not key_secret:
            raise NotConfiguredError(
                "Razorpay is not configured: set RAZORPAY_KEY_ID and "
                "RAZORPAY_KEY_SECRET (see README 'Billing setup').")
        self.key_id = key_id
        self.plan_id = plan_id
        if _client is not None:
            self._client = _client
        else:
            import razorpay

            self._client = razorpay.Client(auth=(key_id, key_secret))

    @property
    def configured(self) -> bool:
        return True

    def ensure_plan(self) -> str:
        """The Razorpay plan id for the ₹5,000/month offer: the
        configured ``RAZORPAY_PLAN_ID`` when set, else create the
        plan once via the API and return its id (the operator records
        it as RAZORPAY_PLAN_ID so it is not created twice)."""
        if self.plan_id:
            return self.plan_id
        plan = self._client.plan.create({
            "period": PLAN_INTERVAL,
            "interval": PLAN_INTERVAL_COUNT,
            "item": {
                "name": PLAN_NAME,
                "amount": PLAN_AMOUNT_PAISE,
                "currency": PLAN_CURRENCY,
                "description": (
                    "AI voice receptionist for one clinic — answers "
                    "calls, books appointments, sends reminders."),
            },
        })
        self.plan_id = plan["id"]
        logger.info("razorpay_plan_created plan_id=%s", plan["id"])
        return plan["id"]

    def create_subscription(self, notes: dict | None = None) -> dict:
        """Create a Razorpay subscription for the plan and return
        ``{"subscription_id", "short_url", "plan_id", "status"}``.
        ``short_url`` is the checkout/payment link the clinic owner
        opens to authorise the UPI AutoPay / card mandate; the
        subscription only becomes ``active`` when Razorpay reports
        ``subscription.activated`` on the webhook — this call never
        marks a clinic active by itself."""
        plan_id = self.ensure_plan()
        sub = self._client.subscription.create({
            "plan_id": plan_id,
            "total_count": SUBSCRIPTION_TOTAL_COUNT,
            "customer_notify": 1,
            "notes": notes or {},
        })
        logger.info("razorpay_subscription_created subscription_id=%s",
                    sub.get("id"))
        return {
            "subscription_id": sub["id"],
            "short_url": sub.get("short_url"),
            "plan_id": plan_id,
            "status": sub.get("status", "created"),
        }


def build_razorpay_client(settings) -> RazorpayClient:
    """Client from the app settings, or NotConfiguredError when the
    keys are unset (fail closed, never a fake client)."""
    return RazorpayClient(settings.billing.key_id,
                          settings.billing.key_secret,
                          plan_id=settings.billing.plan_id)


# -- webhook application --------------------------------------------------

def _unix_to_dt(value) -> datetime | None:
    """Razorpay unix timestamps (seconds) -> aware UTC datetime."""
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _subscription_entity(payload: dict) -> tuple[dict, str | None]:
    """The subscription entity inside a webhook payload, wherever
    Razorpay nests it, plus its id. ``subscription.*`` events carry
    ``payload.subscription.entity``; ``payment.*`` events carry the
    subscription id on the payment entity (``subscription_id``) when
    the payment belongs to a subscription."""
    sub = payload.get("subscription") or {}
    entity = sub.get("entity") or {}
    if entity.get("id"):
        return entity, entity["id"]
    payment = payload.get("payment") or {}
    payment_entity = payment.get("entity") or {}
    sub_id = payment_entity.get("subscription_id")
    if sub_id:
        return {}, sub_id
    return {}, None


def apply_webhook_event(store, payload: dict,
                        now: datetime | None = None) -> dict:
    """Apply one verified Razorpay webhook payload to the store.

    Idempotent on Razorpay's event id: a replayed event is recorded
    once and the second delivery returns ``{"applied": False,
    "reason": "duplicate"}`` without touching the clinic or writing
    a second audit row. Returns ``{"applied": bool, "clinic_id",
    "status", "reason"}``. The store is duck-typed (PostgresStore
    implements the methods used); a store without them raises
    BillingError, so a webhook can never silently apply nowhere.

    The clinic is resolved by the Razorpay subscription id (stored
    on the clinic at subscribe time). An event for an unknown
    subscription is recorded (so the money trail is not lost) and
    reported as ignored — it must not flip some other clinic.
    """
    now = now or datetime.now(UTC)
    event_id = payload.get("id")
    event_type = payload.get("event", "")
    if not event_id or not isinstance(event_id, str):
        raise BillingError(
            "Razorpay webhook payload has no string 'id' — refusing "
            "to apply an event that cannot be deduplicated.")
    if not hasattr(store, "record_billing_event"):
        raise BillingError(
            "billing webhooks need the Postgres backend "
            "(set DATABASE_URL).")
    existing = store.get_billing_event(event_id)
    if existing is not None:
        logger.info("razorpay_webhook_duplicate event_id=%s event=%s",
                    event_id, event_type)
        return {"applied": False, "clinic_id": existing.get("clinic_id"),
                "status": existing.get("status", ""), "reason": "duplicate"}
    entity, subscription_id = _subscription_entity(payload)
    clinic_id = None
    if subscription_id:
        clinic_id = store.get_clinic_by_subscription_id(subscription_id)
    # Record the event first (the audit trail + the idempotency key),
    # then apply the status change, so a crash between the two still
    # leaves the event on record instead of applying it twice.
    store.record_billing_event(
        clinic_id, event_id, event_type, subscription_id, payload)
    if clinic_id is None:
        logger.warning(
            "razorpay_webhook_unknown_subscription event_id=%s event=%s",
            event_id, event_type)
        return {"applied": False, "clinic_id": None, "status": "",
                "reason": "unknown subscription"}
    scoped = store.for_clinic(clinic_id)
    state = scoped.get_subscription_state(clinic_id)
    current = state.get("status") or "not_configured"
    new_status = transition_status(current, event_type)
    if new_status is None:
        scoped.log_audit(
            actor="razorpay", action="billing_event_recorded",
            entity_type="subscription", entity_id=subscription_id or "",
            details={"event": event_type, "razorpay_event_id": event_id},
            clinic_id=clinic_id)
        return {"applied": True, "clinic_id": clinic_id,
                "status": current, "reason": "recorded only"}
    updates: dict = {"status": new_status,
                     "subscription_id": subscription_id}
    if new_status == "active":
        updates["active"] = True
        updates["past_due_since"] = None
        updates["grace_until"] = None
        period_end = _unix_to_dt(entity.get("current_end"))
        if period_end is not None:
            updates["current_period_end"] = period_end
        customer_id = entity.get("customer_id")
        if customer_id:
            updates["razorpay_customer_id"] = customer_id
    elif new_status == "past_due":
        updates["active"] = False
        updates["past_due_since"] = now
        updates["grace_until"] = now + timedelta(days=GRACE_DAYS)
    elif new_status in ("cancelled", "expired"):
        updates["active"] = False
        updates["past_due_since"] = None
        updates["grace_until"] = None
    scoped.update_subscription(clinic_id, **updates)
    scoped.log_audit(
        actor="razorpay", action=f"billing_{event_type.replace('.', '_')}",
        entity_type="subscription", entity_id=subscription_id or "",
        details={"event": event_type, "razorpay_event_id": event_id,
                 "from_status": current, "to_status": new_status},
        clinic_id=clinic_id)
    logger.info(
        "razorpay_webhook_applied event=%s clinic_id=%s status=%s->%s",
        event_type, clinic_id, current, new_status)
    return {"applied": True, "clinic_id": clinic_id,
            "status": new_status, "reason": "applied"}
