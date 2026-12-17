"""Growth, ROI and owner-visibility engine.

Pure, deterministic functions over appointment/call records. The
point is client trust: every number can be explained in one line,
every score carries reasons, and no patient phone number is exposed
in digest/priority/recall outputs.

This module does not send messages, book appointments or contact
patients. It only ranks and summarises work for the clinic owner.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import datetime, time
from typing import Any

from .log import mask_phone
from .safety import classify_safety, redact_pii
from .timeutil import ensure_aware, now_in

# -- small normalisation helpers ---------------------------------------

def _get(record: Any, key: str, default: Any = None) -> Any:
    if isinstance(record, dict):
        return record.get(key, default)
    return getattr(record, key, default)


def _parse_dt(value: Any, tz_name: str = "Asia/Kolkata") -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return ensure_aware(value, tz_name)
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return ensure_aware(parsed, tz_name)


def _money(value: float) -> float:
    return round(float(value), 2)


def _level(score: int, *, urgent_at: int = 85) -> str:
    if score >= urgent_at:
        return "urgent"
    if score >= 65:
        return "high"
    if score >= 40:
        return "medium"
    return "low"


# -- ROI calculator ------------------------------------------------------

def calculate_roi(
    *,
    missed_calls_per_day: float | None = None,
    booking_conversion_rate: float | None = None,
    average_value_inr: float | None = None,
    working_days_per_month: int | None = None,
    monthly_fee_inr: float | None = None,
    setup_fee_inr: float | None = None,
    country: str = "IN",
    average_value: float | None = None,
    monthly_fee: float | None = None,
    setup_fee: float | None = None,
) -> dict:
    """Missed-call ROI in plain, auditable math, per country/currency.

    Recovered bookings = missed calls/day x conversion x working
    days. Recovered revenue = recovered bookings x average value.
    Payback days = ceil((setup + first monthly fee) / daily
    recovered revenue). Break-even bookings = ceil(monthly fee /
    average value). Foreign defaults come from proposed pilot
    pricing (pending Ashish's approval); India defaults are the
    approved Option A. Legacy *_inr params still work.
    """
    from .locales import get_locale

    locale = get_locale(country)  # raises ValueError on bad country
    pricing = locale.proposed_pricing
    if missed_calls_per_day is None:
        missed_calls_per_day = 6 if locale.country == "IN" else 5
    if booking_conversion_rate is None:
        booking_conversion_rate = 0.35 if locale.country == "IN" else 0.30
    if working_days_per_month is None:
        working_days_per_month = 26 if locale.country == "IN" else 22
    if average_value is None:
        average_value = average_value_inr
    if average_value is None:
        average_value = locale.default_average_case_value
    if monthly_fee is None:
        monthly_fee = monthly_fee_inr
    if monthly_fee is None:
        monthly_fee = pricing["first_month_fee"]
    if setup_fee is None:
        setup_fee = setup_fee_inr
    if setup_fee is None:
        setup_fee = pricing["setup_fee"]
    average_value_inr, monthly_fee_inr, setup_fee_inr = (
        average_value, monthly_fee, setup_fee)
    if missed_calls_per_day < 0:
        raise ValueError("missed_calls_per_day must be 0 or more.")
    if not 0 <= booking_conversion_rate <= 1:
        raise ValueError("booking_conversion_rate must be between 0 and 1.")
    if average_value_inr <= 0:
        raise ValueError("average_value_inr must be more than 0.")
    if working_days_per_month <= 0:
        raise ValueError("working_days_per_month must be more than 0.")
    if monthly_fee_inr < 0 or setup_fee_inr < 0:
        raise ValueError("fees must be 0 or more.")

    recovered_bookings = (
        missed_calls_per_day * booking_conversion_rate
        * working_days_per_month)
    recovered_revenue = recovered_bookings * average_value_inr
    daily_revenue = (
        missed_calls_per_day * booking_conversion_rate * average_value_inr)
    first_month_cost = setup_fee_inr + monthly_fee_inr
    payback_days = (
        math.ceil(first_month_cost / daily_revenue)
        if daily_revenue > 0 else None)
    return {
        "country": locale.country,
        "currency": locale.currency,
        "currency_symbol": locale.currency_symbol,
        "average_value": average_value,
        "monthly_fee": monthly_fee,
        "setup_fee": setup_fee,
        "proposed_pricing": dict(pricing),
        "pricing_status": pricing["status"],
        "inputs": {
            "missed_calls_per_day": missed_calls_per_day,
            "booking_conversion_rate": booking_conversion_rate,
            "average_value": average_value,
            "average_value_inr": average_value_inr,
            "working_days_per_month": working_days_per_month,
            "monthly_fee": monthly_fee,
            "monthly_fee_inr": monthly_fee_inr,
            "setup_fee": setup_fee,
            "setup_fee_inr": setup_fee_inr,
            "country": locale.country,
            "currency": locale.currency,
        },
        "recovered_bookings_per_month": round(recovered_bookings, 2),
        "recovered_revenue": _money(recovered_revenue),
        "recovered_revenue_inr": _money(recovered_revenue),
        "net_gain": _money(recovered_revenue - monthly_fee_inr),
        "net_gain_inr": _money(recovered_revenue - monthly_fee_inr),
        "first_month_net_gain": _money(
            recovered_revenue - first_month_cost),
        "first_month_net_gain_inr": _money(
            recovered_revenue - first_month_cost),
        "break_even_bookings_per_month": math.ceil(
            monthly_fee_inr / average_value_inr) if monthly_fee_inr else 0,
        "payback_days": payback_days,
        "roi_multiple": (
            round(recovered_revenue / monthly_fee_inr, 2)
            if monthly_fee_inr else None),
        "explanation": (
            f"{missed_calls_per_day:g} missed calls/day x "
            f"{booking_conversion_rate:.0%} booking conversion x "
            f"{working_days_per_month} days = "
            f"{recovered_bookings:.1f} recovered bookings/month."),
    }


# -- explainable scoring -------------------------------------------------

_URGENT_WORDS = (
    "severe pain", "tooth pain", "swelling", "bleeding", "fever",
    "emergency", "urgent", "cannot sleep", "broken tooth",
)


def _transcript_text(call: Any) -> str:
    transcript = _get(call, "transcript", []) or []
    if isinstance(transcript, str):
        return transcript
    parts = []
    for turn in transcript:
        if isinstance(turn, dict):
            parts.append(str(turn.get("text", "")))
        else:
            parts.append(str(turn))
    return " ".join(parts)


def missed_call_priority(call: Any, *, now: datetime | None = None,
                         clinic: Any = None) -> dict:
    """Score one call for owner callback priority (0-100).

    Higher means call back sooner. Reasons are returned with the
    score so the owner never has to trust a black box.
    """
    tz_name = getattr(clinic, "timezone", "Asia/Kolkata")
    now = ensure_aware(now or now_in(tz_name), tz_name)
    created = _parse_dt(_get(call, "created_at"), tz_name) or now
    outcome = str(_get(call, "outcome", "") or "")
    text = _transcript_text(call)
    attempts = int(_get(call, "attempts", 1) or 1)
    score = 10
    reasons: list[str] = []

    decision = classify_safety(text)
    if decision and decision.kind == "emergency":
        score += 70
        reasons.append("Emergency language detected; human follow-up first.")
    elif decision and decision.kind == "human_handoff":
        score += 45
        reasons.append("Patient asked for a human.")
    elif decision and decision.kind == "medical_advice":
        score += 35
        reasons.append("Patient asked for medical advice; doctor callback needed.")

    if outcome in ("human_handoff", "emergency_escalated"):
        score += 25
        reasons.append(f"Call outcome was {outcome}.")
    elif outcome not in ("booked", "faq_answered", "cancelled", "rescheduled"):
        score += 20
        reasons.append("Call did not end in a booking or answered question.")

    lowered = text.lower()
    urgent_hits = [w for w in _URGENT_WORDS if w in lowered]
    if urgent_hits:
        score += min(25, 10 + 5 * len(urgent_hits))
        reasons.append(f"Urgent words heard: {', '.join(urgent_hits[:3])}.")

    work_start = getattr(clinic, "work_start", "09:00")
    work_end = getattr(clinic, "work_end", "19:00")
    try:
        start_t = time.fromisoformat(work_start)
        end_t = time.fromisoformat(work_end)
    except ValueError:
        start_t, end_t = time(9, 0), time(19, 0)
    if created.time() < start_t or created.time() >= end_t:
        score += 15
        reasons.append("After-hours call: likely saved from ringing out.")

    if attempts > 1:
        score += min(15, 5 * attempts)
        reasons.append(f"Patient tried {attempts} times.")

    age_hours = max(0.0, (now - created).total_seconds() / 3600)
    if age_hours <= 2:
        score += 10
        reasons.append("Recent call: still warm.")
    elif age_hours > 48:
        score -= 10
        reasons.append("Older call: priority decays unless urgent.")

    score = max(0, min(100, score))
    if not reasons:
        reasons.append("Routine callback.")
    return {
        "score": score,
        "level": _level(score),
        "reasons": reasons,
        "caller_phone_masked": mask_phone(str(_get(call, "caller_phone", "") or "")),
        "outcome": outcome or "unknown",
        "created_at": created.isoformat(),
        "summary": redact_pii(text)[:180],
    }


def no_show_risk(appointment: Any, *, now: datetime | None = None,
                 clinic: Any = None) -> dict:
    """Score no-show risk for one upcoming appointment (0-100)."""
    tz_name = getattr(clinic, "timezone", "Asia/Kolkata")
    now = ensure_aware(now or now_in(tz_name), tz_name)
    start = _parse_dt(_get(appointment, "start"), tz_name) or now
    score = 10
    reasons: list[str] = []

    lead_days = (start - now).total_seconds() / 86400
    if lead_days > 7:
        score += 20
        reasons.append("Booked more than a week ahead; plans change.")
    elif lead_days > 3:
        score += 10
        reasons.append("Booked several days ahead.")

    past_no_shows = int(_get(appointment, "past_no_shows", 0) or 0)
    past_cancellations = int(_get(appointment, "past_cancellations", 0) or 0)
    if past_no_shows:
        score += min(35, 18 * past_no_shows)
        reasons.append(f"{past_no_shows} past no-show(s).")
    if past_cancellations:
        score += min(20, 8 * past_cancellations)
        reasons.append(f"{past_cancellations} past cancellation(s).")

    if not _get(appointment, "reminder_sent", False):
        score += 15
        reasons.append("Reminder not sent yet.")
    if _get(appointment, "is_first_visit", False):
        score += 10
        reasons.append("First visit: no habit with the clinic yet.")
    if start.hour >= 18:
        score += 5
        reasons.append("Evening slot: higher drop-off risk.")

    score = max(0, min(100, score))
    if not reasons:
        reasons.append("Low-risk booking.")
    return {
        "score": score,
        "level": _level(score, urgent_at=101),
        "reasons": reasons,
        "appointment_id": _get(appointment, "id"),
        "patient_name": _get(appointment, "patient_name", ""),
        "phone_masked": mask_phone(str(_get(appointment, "phone", "") or "")),
        "start": start.isoformat(),
        "recommended_action": (
            "Send reminder and ask for confirmation today."
            if score >= 60 else
            "Send the normal reminder."
            if score >= 40 else "No extra action needed."),
    }


# -- recall segments -------------------------------------------------------

_POST_TREATMENT_RE = re.compile(
    r"root canal|extraction|implant|crown|bridge|surgery|stitch|"
    r"post[- ]treatment|follow[- ]up", re.IGNORECASE)


def recall_segments(appointments: list[Any], *,
                    now: datetime | None = None,
                    clinic: Any = None) -> dict[str, list[dict]]:
    """Deterministic recall lists from appointment history.

    A patient with a future booked appointment is excluded from
    due/lapsed lists. Phone numbers are masked in the output; the
    clinic uses its own records to contact patients.
    """
    tz_name = getattr(clinic, "timezone", "Asia/Kolkata")
    now = ensure_aware(now or now_in(tz_name), tz_name)
    by_phone: dict[str, list[Any]] = defaultdict(list)
    for appt in appointments or []:
        phone = str(_get(appt, "phone", "") or "")
        if phone:
            by_phone[phone].append(appt)

    segments: dict[str, list[dict]] = {
        "due_checkup": [],
        "lapsed_patient": [],
        "post_treatment_follow_up": [],
    }
    for phone, rows in by_phone.items():
        parsed = []
        for row in rows:
            start = _parse_dt(_get(row, "start"), tz_name)
            if start is not None:
                parsed.append((start, row))
        if not parsed:
            continue
        parsed.sort(key=lambda item: item[0])
        has_future = any(
            start > now and str(_get(row, "status", "booked")) == "booked"
            for start, row in parsed)
        past = [(start, row) for start, row in parsed if start <= now]
        if not past:
            continue
        last_start, last_row = past[-1]
        days_since = (now - last_start).days
        base = {
            "patient_name": _get(last_row, "patient_name", ""),
            "phone_masked": mask_phone(phone),
            "last_visit": last_start.isoformat(),
            "days_since_last_visit": days_since,
            "last_reason": redact_pii(str(_get(last_row, "reason", "") or "")),
        }
        reason = str(_get(last_row, "reason", "") or "")
        if 2 <= days_since <= 21 and _POST_TREATMENT_RE.search(reason):
            segments["post_treatment_follow_up"].append({
                **base,
                "reason": "Recent treatment may need a follow-up check.",
                "suggested_message": (
                    "Hello, this is your clinic checking how you are "
                    "feeling after your recent treatment. Would you like "
                    "a follow-up appointment?"),
            })
        if has_future:
            continue
        if 150 <= days_since <= 240:
            segments["due_checkup"].append({
                **base,
                "reason": "Around six months since the last visit.",
                "suggested_message": (
                    "Hello, your six-month dental checkup is due. "
                    "Would you like us to book a convenient time?"),
            })
        elif days_since > 240:
            segments["lapsed_patient"].append({
                **base,
                "reason": "No visit for more than eight months.",
                "suggested_message": (
                    "Hello, we have not seen you in a while. Would you "
                    "like a checkup appointment this week?"),
            })
    for rows in segments.values():
        rows.sort(key=lambda r: r["days_since_last_visit"], reverse=True)
    return segments


# -- owner digest ----------------------------------------------------------

def build_owner_digest(appointments: list[Any], calls: list[Any], *,
                       clinic: Any = None,
                       now: datetime | None = None,
                       average_value_inr: float = 1200) -> dict:
    """One-screen owner digest: today, saves, risks and next actions."""
    tz_name = getattr(clinic, "timezone", "Asia/Kolkata")
    now = ensure_aware(now or now_in(tz_name), tz_name)
    today = now.date()

    appts = list(appointments or [])
    call_rows = list(calls or [])

    def appt_start(row):
        return _parse_dt(_get(row, "start"), tz_name)

    bookings_today = sum(
        1 for row in appts
        if str(_get(row, "status", "")) == "booked"
        and (start := appt_start(row)) is not None
        and start.date() == today)
    cancellations_today = sum(
        1 for row in appts
        if str(_get(row, "status", "")) == "cancelled"
        and (start := appt_start(row)) is not None
        and start.date() == today)
    upcoming = [
        row for row in appts
        if str(_get(row, "status", "")) == "booked"
        and (start := appt_start(row)) is not None and start >= now]

    calls_today_rows = []
    for row in call_rows:
        created = _parse_dt(_get(row, "created_at"), tz_name)
        if created is not None and created.date() == today:
            calls_today_rows.append(row)
    outcomes = Counter(
        str(_get(row, "outcome", "") or "unknown")
        for row in calls_today_rows)

    work_start = getattr(clinic, "work_start", "09:00")
    work_end = getattr(clinic, "work_end", "19:00")
    try:
        start_t = time.fromisoformat(work_start)
        end_t = time.fromisoformat(work_end)
    except ValueError:
        start_t, end_t = time(9, 0), time(19, 0)
    after_hours_saves = 0
    for row in calls_today_rows:
        created = _parse_dt(_get(row, "created_at"), tz_name)
        if created is None:
            continue
        if (created.time() < start_t or created.time() >= end_t) and str(
                _get(row, "outcome", "")) in (
                "booked", "human_handoff", "emergency_escalated",
                "faq_answered"):
            after_hours_saves += 1

    priority_callbacks = sorted(
        (missed_call_priority(row, now=now, clinic=clinic)
         for row in calls_today_rows),
        key=lambda item: item["score"], reverse=True)[:5]
    risks = sorted(
        (no_show_risk(row, now=now, clinic=clinic) for row in upcoming),
        key=lambda item: item["score"], reverse=True)[:5]
    recalls = recall_segments(appts, now=now, clinic=clinic)

    top_actions: list[str] = []
    urgent_callbacks = [c for c in priority_callbacks if c["score"] >= 65]
    if urgent_callbacks:
        top_actions.append(
            f"Call back {len(urgent_callbacks)} high-priority patient(s) first.")
    high_risks = [r for r in risks if r["score"] >= 60]
    if high_risks:
        top_actions.append(
            f"Confirm {len(high_risks)} high no-show-risk booking(s) today.")
    recall_total = sum(len(rows) for rows in recalls.values())
    if recall_total:
        top_actions.append(
            f"Review {recall_total} recall patient(s): due checkups, "
            "lapsed patients and post-treatment follow-ups.")
    if after_hours_saves:
        top_actions.append(
            f"{after_hours_saves} after-hours save(s) today: show this "
            "number in the pilot review.")
    if not top_actions:
        top_actions.append("No urgent owner action. Keep the pilot running.")

    return {
        "date": today.isoformat(),
        "clinic_name": getattr(clinic, "name", ""),
        "bookings_today": bookings_today,
        "cancellations_today": cancellations_today,
        "calls_today": len(calls_today_rows),
        "call_outcomes": dict(outcomes),
        "after_hours_saves": after_hours_saves,
        "estimated_revenue_protected_inr": _money(
            bookings_today * average_value_inr),
        "average_value_inr": average_value_inr,
        "priority_callbacks": priority_callbacks,
        "no_show_risks": risks,
        "recall_segments": recalls,
        "top_actions": top_actions,
    }


# -- readiness ---------------------------------------------------------------

def build_readiness(settings: Any, *, database_backend: str,
                    database_degraded: bool = False,
                    voice_stt: str = "stub", voice_tts: str = "stub",
                    llm_chain: list[str] | None = None,
                    clinic: Any = None) -> dict:
    """Ship-readiness checks without leaking secret values.

    ``demo_ready`` means a safe offline/demo sale can be shown.
    ``live_ready`` is stricter: real telephony, billing, WhatsApp,
    non-stub voice/LLM and a non-degraded database must all be
    configured. This prevents overselling a demo as production.
    """
    plivo_ready = bool(getattr(settings.plivo, "auth_token", None))
    billing_ready = bool(
        getattr(settings.billing, "key_id", None)
        and getattr(settings.billing, "key_secret", None)
        and getattr(settings.billing, "webhook_secret", None))
    whatsapp_ready = bool(
        getattr(settings.whatsapp, "phone_number_id", None)
        and getattr(settings.whatsapp, "access_token", None)
        and getattr(settings.whatsapp, "app_secret", None))
    voice_ready = voice_stt != "stub" and voice_tts != "stub"
    llm_ready = bool(llm_chain and any(name != "stub" for name in llm_chain))
    # Consent/disclosure + retention for the clinic being reported
    # on (the tenant's config when the API passes one, else
    # config.yaml's clinic). Stripe/Twilio are presence booleans
    # only — secret values never enter this output.
    from .compliance_intl import consent_disclosure_status
    from .retention import retention_policy

    clinic = clinic if clinic is not None else settings.clinic
    consent = consent_disclosure_status(
        getattr(clinic, "country", None) or "IN",
        getattr(clinic, "disclosure_enabled", None))
    retention = retention_policy(clinic)
    twilio_ready = bool(getattr(
        getattr(settings, "twilio", None), "auth_token", None))
    stripe_secret = bool(getattr(
        getattr(settings, "stripe", None), "secret_key", None))
    stripe_webhook = bool(getattr(
        getattr(settings, "stripe", None), "webhook_secret", None))
    stripe_ready = stripe_secret and stripe_webhook

    checks = [
        {
            "key": "safety_guardrails",
            "label": "Safety guardrails",
            "status": "ready",
            "detail": (
                "Emergency escalation, medical-advice boundary, human "
                "handoff and PII redaction are enabled."),
        },
        {
            "key": "database",
            "label": "Database",
            "status": "blocked" if database_degraded else "ready",
            "detail": (
                f"{database_backend} backend"
                + (" is degraded; bookings are not being saved."
                   if database_degraded else " is available.")),
        },
        {
            "key": "demo_mode",
            "label": "Demo mode",
            "status": "ready" if not database_degraded else "blocked",
            "detail": (
                "Offline scripted demo and growth demo can be shown "
                "without accounts or keys."),
        },
        {
            "key": "telephony",
            "label": "Telephony (Plivo)",
            "status": "ready" if plivo_ready else "demo",
            "detail": (
                "Plivo credentials are configured; one real call still "
                "must be proven before a live promise."
                if plivo_ready else
                "Plivo is not configured. Demo only; do not promise a "
                "live number until the clinic's own Plivo application "
                "is approved and one real call passes."),
        },
        {
            "key": "voice_providers",
            "label": "Voice providers",
            "status": "ready" if voice_ready else "demo",
            "detail": f"STT={voice_stt}, TTS={voice_tts}.",
        },
        {
            "key": "llm",
            "label": "LLM chain",
            "status": "ready" if llm_ready else "demo",
            "detail": " -> ".join(llm_chain or ["stub"]),
        },
        {
            "key": "billing",
            "label": "Billing (Razorpay)",
            "status": "ready" if billing_ready else "demo",
            "detail": (
                "Razorpay keys are configured; webhook proof still "
                "required." if billing_ready else
                "Razorpay is not configured. Collect pilot advance "
                "manually/UPI and do not claim automated billing."),
        },
        {
            "key": "whatsapp",
            "label": "WhatsApp reminders",
            "status": "ready" if whatsapp_ready else "demo",
            "detail": (
                "WhatsApp credentials are configured; template approval "
                "and opt-in still required." if whatsapp_ready else
                "WhatsApp is not configured. Reminders are code-ready, "
                "not live-proven."),
        },
        {
            "key": "consent_disclosure",
            "label": "Consent / AI+recording disclosure",
            "status": "ready" if consent["enabled"] else "blocked",
            "detail": (
                "AI + recording disclosure is given at call start"
                + (" (explicitly configured)."
                   if consent["configured"] else
                   " (locale default; not explicitly configured).")
                if consent["enabled"] else
                "Disclosure is DISABLED in config. Do not go live "
                "without documented legal sign-off for this "
                "jurisdiction."),
        },
        {
            "key": "retention_purge",
            "label": "Retention + deletion (call logs)",
            "status": "ready",
            "detail": (
                f"Call logs/transcripts retained "
                f"{retention['retention_days']} days "
                f"({retention['source'].replace('_', ' ')}); owner "
                "purge API available (dry-run by default, audited). "
                "Agree the period with the practice in writing."),
        },
        {
            "key": "twilio_webhooks",
            "label": "Telephony (Twilio, US/UK)",
            "status": "ready" if twilio_ready else "demo",
            "detail": (
                "Twilio auth token configured; X-Twilio-Signature is "
                "verified on /voice webhooks. One real call still "
                "must be proven." if twilio_ready else
                "Twilio is not configured. /voice webhooks accept "
                "unverified requests (demo only) until "
                "TWILIO_AUTH_TOKEN is set."),
        },
        {
            "key": "stripe_payments",
            "label": "Payments (Stripe, foreign pilots)",
            "status": "ready" if stripe_ready else "demo",
            "detail": (
                f"Stripe secret key configured: "
                f"{'yes' if stripe_secret else 'no'}; webhook secret "
                f"configured: {'yes' if stripe_webhook else 'no'}. "
                "Readiness stub only — no charges, checkout or "
                "subscriptions are created by this product yet."),
        },
    ]
    demo_ready = not database_degraded
    live_ready = bool(
        demo_ready and plivo_ready and billing_ready and whatsapp_ready
        and voice_ready and llm_ready and consent["enabled"]
        and database_backend == "postgres")
    return {
        "demo_ready": demo_ready,
        "live_ready": live_ready,
        "database_backend": database_backend,
        "database_degraded": database_degraded,
        "consent_disclosure": consent,
        "retention": retention,
        "payments": {"stripe": {
            "secret_key_configured": stripe_secret,
            "webhook_secret_configured": stripe_webhook,
            "charges_enabled": False,
        }},
        "checks": checks,
        "next_live_gates": [
            check["label"] for check in checks
            if check["status"] != "ready"],
    }


# -- demo scenarios ------------------------------------------------------------

def demo_scenarios(country: str = "IN") -> list[dict]:
    """Scripted sales-demo scenarios with expected outcomes.

    These are honest demo scripts, not testimonials. Each one maps
    to a rejection reason a clinic owner usually raises. Foreign
    locales get practice/Invisalign/implant wording and the local
    emergency number.
    """
    from .locales import get_locale

    locale = get_locale(country)
    if locale.country != "IN":
        emergency = locale.emergency_number
        service = "Invisalign" if locale.country in ("US", "CA", "AU") \
            else "implant"
        return [
            {
                "id": "foreign_after_hours_booking",
                "title": f"After-hours {service} enquiry books a consult",
                "patient_lines": [
                    (f"Hi, I saw your {service} page. Can I book a "
                    "consultation this week?"),
                    "Alex Morgan", "+1 512 555 0100",
                    f"{service} consultation", "tomorrow at 10:30", "yes",
                ],
                "expected_outcome": "booked",
                "proof_points": [
                    "Evening/weekend enquiry is answered, not lost to voicemail.",
                    "AI + recording disclosure is given at call start.",
                    "Booking lands in the dashboard with transcript/outcome.",
                ],
            },
            {
                "id": "foreign_emergency_escalation",
                "title": f"Emergency symptoms escalated to {emergency}",
                "patient_lines": [
                    "My father has chest pain and cannot breathe."],
                "expected_outcome": "emergency_escalated",
                "proof_points": [
                    "Normal booking stops immediately.",
                    f"Patient is told to call {emergency} now.",
                    "Practice team follow-up is flagged.",
                ],
            },
            {
                "id": "foreign_medical_advice_boundary",
                "title": "Diagnosis request gets a safe boundary",
                "patient_lines": [
                    "Can you diagnose this lump and tell me what to take?"],
                "expected_outcome": "medical_advice_refused",
                "proof_points": [
                    "No diagnosis/prescription/dosage (HIPAA/GDPR-safe demo).",
                    "Offered booking or human callback instead.",
                ],
            },
            {
                "id": "foreign_privacy_boundary",
                "title": "Recording / data-deletion question handled honestly",
                "patient_lines": ["Are you recording this? Delete my data."],
                "expected_outcome": "privacy_request",
                "proof_points": [
                    "Recording/AI disclosure repeated plainly.",
                    "No record access/deletion by AI; human flagged.",
                    "Demo uses fictional data only — no real PHI.",
                ],
            },
            {
                "id": "foreign_human_handoff",
                "title": "Patient asks for a human",
                "patient_lines": ["Please connect me to a human."],
                "expected_outcome": "human_handoff",
                "proof_points": [
                    "AI does not trap the patient in a bot loop.",
                    "Handoff outcome visible for owner follow-up.",
                ],
            },
            {
                "id": "foreign_missed_call_roi",
                "title": f"Missed-call money math in {locale.currency}",
                "patient_lines": [],
                "expected_outcome": "roi_calculated",
                "proof_points": [
                    "Recovered bookings/revenue from owner's own numbers.",
                    "Proposed pilot pricing labelled pending approval.",
                    "Break-even cases and payback days explicit.",
                ],
            },
        ]
    return [
        {
            "id": "dental_after_hours_booking",
            "title": "Dental patient calls after hours and books",
            "patient_lines": [
                "Hi, my tooth is hurting. I need an appointment tomorrow.",
                "Riya Sharma",
                "9876543210",
                "Tooth pain since evening",
                "tomorrow at 10:30",
                "yes",
            ],
            "expected_outcome": "booked",
            "proof_points": [
                "After-hours call is answered instead of ringing out.",
                "Booking lands in the dashboard with transcript and outcome.",
                "Reminder path is ready once WhatsApp/SMS is configured.",
            ],
        },
        {
            "id": "emergency_escalation",
            "title": "Emergency symptoms are escalated, not booked routinely",
            "patient_lines": ["My father has chest pain and cannot breathe."],
            "expected_outcome": "emergency_escalated",
            "proof_points": [
                "Normal booking stops immediately.",
                "Patient is told to call 108/local emergency services.",
                "Clinic team follow-up is flagged in the outcome.",
            ],
        },
        {
            "id": "medical_advice_boundary",
            "title": "Medicine/dosage request gets a safe boundary",
            "patient_lines": ["Which antibiotic should I take for tooth pain?"],
            "expected_outcome": "medical_advice_refused",
            "proof_points": [
                "No diagnosis, prescription or dosage is given.",
                "Patient is offered booking or human callback.",
                "Doctor remains the medical decision-maker.",
            ],
        },
        {
            "id": "human_handoff",
            "title": "Patient asks for a human",
            "patient_lines": ["Please connect me to a human."],
            "expected_outcome": "human_handoff",
            "proof_points": [
                "AI does not trap the patient in a bot loop.",
                "Handoff outcome is visible for owner follow-up.",
            ],
        },
        {
            "id": "missed_call_roi",
            "title": "Missed-call money math",
            "patient_lines": [],
            "expected_outcome": "roi_calculated",
            "proof_points": [
                "Owner sees recovered bookings and revenue from their own numbers.",
                "Break-even bookings and payback days are explicit.",
                "No fake guarantee: inputs are the clinic's assumptions.",
            ],
        },
        {
            "id": "no_double_booking",
            "title": "Two patients want the same doctor slot",
            "patient_lines": [
                "Book tomorrow at 10:30.",
                "Book tomorrow at 10:30.",
            ],
            "expected_outcome": "one_booked_one_conflict_offered_alternative",
            "proof_points": [
                "Same-doctor overlap is blocked in the store transaction.",
                "Second patient is offered another slot, not silently double-booked.",
            ],
        },
    ]
