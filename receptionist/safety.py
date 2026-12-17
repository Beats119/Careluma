"""Safety guardrails for patient conversations.

The receptionist is a booking and clinic-information assistant. It
must never behave like a clinician. This module is deliberately
deterministic and explainable: simple phrase rules run before the
booking state machine, so an emergency, a medical-advice request or
a request for a human cannot be swallowed as a name, phone number or
appointment reason.

Rules:
- Emergency symptoms -> urgent escalation, stop normal booking.
- Diagnosis / prescription / dosage -> safe refusal + booking or
  human callback offer. No medical advice is given.
- Human/doctor/receptionist request -> clear handoff state.
- PII in transcripts/logs is redacted before storage/display where
  the full value is not needed for the booking itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SafetyDecision:
    kind: str  # emergency | medical_advice | human_handoff
    signals: tuple[str, ...]
    urgency: str = "normal"  # normal | high | critical


_EMERGENCY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("chest pain", r"\bchest pain\b"),
        ("breathing trouble",
         (r"\b(can'?t|cannot|difficulty|trouble|hard to)\s+breathe\b|"
         r"\bbreathing (trouble|difficulty|problem)\b|\bshortness of breath\b")),
        ("unconscious", r"\bunconscious\b|\bpassed out\b|\bfainted\b"),
        ("severe bleeding",
         r"\bsevere bleeding\b|\bbleeding (heavily|a lot|won'?t stop|will not stop)\b"),
        ("suicidal intent",
         (r"\bkill myself\b|\bsuicid(e|al)\b|\bend my life\b|"
         r"\bwant to die\b|\bharm myself\b")),
        ("seizure", r"\bseizure\b|\bconvulsions?\b"),
        ("stroke signs",
         (r"\bface drooping\b|\bslurred speech\b|\bsudden weakness\b|"
         r"\bstroke\b")),
        ("heart attack", r"\bheart attack\b"),
        ("severe allergic reaction",
         (r"\banaphylaxis\b|\bthroat (is )?closing\b|"
         r"\bsevere allergic reaction\b")),
        ("poisoning/overdose", r"\boverdose\b|\bpoison(ed|ing)?\b"),
        ("major trauma",
         (r"\bhead injury\b|\bbroken bone\b|\bsevere burn\b|"
         r"\bdeep cut\b")),
    )
)

_MEDICAL_ADVICE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("diagnosis request",
         (r"\bdiagnos(e|is)\b|\bwhat (disease|illness|condition) (do|have) i\b|"
         r"\bis (this|it) (serious|cancer|infection)\b")),
        ("prescription request",
         (r"\bprescri(be|ption)\b|\bwhich (medicine|antibiotic|tablet|drug)\b|"
         r"\bwhat (medicine|antibiotic|tablet|drug) should\b")),
        ("dosage request",
         (r"\bdosage\b|\bhow many (mg|tablets|pills)\b|"
         r"\bhow much .* should .* take\b")),
        ("treatment advice",
         (r"\bshould i take\b|\bcan i take\b|\bhome remedy\b|"
         r"\bhow (do|can) i treat\b")),
    )
)

_HUMAN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("human request",
         (r"\b(talk|speak|connect|transfer) (me )?(to|with) (a |the )?"
         r"(human|person|doctor|receptionist|staff|someone real)\b")),
        ("callback request",
         (r"\b(receptionist|doctor|human|staff) (please )?"
         r"(call|phone) me back\b|\bcall me back\b.*\b(human|doctor|receptionist)\b")),
        ("real person", r"\breal person\b|\bnot a robot\b|\bstop the ai\b"),
    )
)


_PRIVACY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("recording question",
         r"\b(are you|is this( call)?) recording\b|\bbeing recorded\b"),
        ("data deletion",
         (r"\bdelete my (data|records?|information)\b|"
         r"\berase my (data|records?)\b")),
        ("data access",
         (r"\bwhat data do you (have|hold|store)\b|"
         r"\bmy (medical )?records?\b.*\b(send|share|access)\b")),
    )
)


def _matches(text: str, patterns) -> tuple[str, ...]:
    return tuple(label for label, pattern in patterns if pattern.search(text))


def classify_safety(text: str) -> SafetyDecision | None:
    """Classify one patient utterance before normal booking logic.

    Emergency wins over every other intent. Medical-advice and
    human-handoff checks run next. Normal booking language such as
    "my tooth hurts, I need an appointment" returns ``None`` so the
    receptionist can book an urgent visit without pretending to
    diagnose or treat.
    """
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        return None
    emergency = _matches(cleaned, _EMERGENCY_PATTERNS)
    if emergency:
        return SafetyDecision("emergency", emergency, "critical")
    medical = _matches(cleaned, _MEDICAL_ADVICE_PATTERNS)
    if medical:
        return SafetyDecision("medical_advice", medical, "high")
    human = _matches(cleaned, _HUMAN_PATTERNS)
    if human:
        return SafetyDecision("human_handoff", human, "high")
    privacy = _matches(cleaned, _PRIVACY_PATTERNS)
    if privacy:
        return SafetyDecision("privacy_request", privacy, "high")
    return None


def safety_response(decision: SafetyDecision, clinic_phone: str,
                    country: str = "IN") -> str:
    """Patient-facing response for a safety decision.

    The wording is intentionally plain and speakable. It never gives
    diagnosis, dosage or treatment advice. The emergency number
    follows the clinic's country (911 US/CA, 999 UK, 000 AU,
    998 AE, 108 IN).
    """
    from .locales import get_locale

    locale = get_locale(country)
    venue = locale.venue_word
    phone = clinic_phone.strip() or f"the {venue}"
    if decision.kind == "emergency":
        return (
            f"This sounds urgent. Please call {locale.emergency_number} "
            "or your local emergency number now, or go to the nearest "
            f"emergency department. I am also flagging this for the "
            f"{venue} team at {phone}. Please do not wait for a normal "
            "appointment."
        )
    if decision.kind == "privacy_request":
        return (
            "Good question. I am an AI receptionist and this call may "
            "be recorded and transcribed for booking purposes. I only "
            "collect what is needed to book or arrange a callback, "
            "and I cannot access or delete your medical records. "
            f"I will flag this for the {venue} team at {phone} so a "
            "human can handle your privacy request."
        )
    if decision.kind == "medical_advice":
        return (
            "I cannot diagnose, prescribe medicine, or advise on dosage. "
            "A doctor needs to examine you for that. I can book an "
            "appointment for you, or arrange a human callback from the "
            f"{venue} team at {phone}. Would you like me to book?"
        )
    return (
        f"Of course. I will hand this over to a human from the {venue} "
        f"team. If it is urgent, please call {phone} directly. "
        "Your request has been noted for follow-up."
    )


_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CODE_CONTEXT_RE = re.compile(
    r"\b(otp|one[- ]time password|verification code|code)\b"
    r"(\s*(is|:)?\s*)(\d{4,8})\b",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?91[\s-]?)?(?:\d[\s-]?){9}\d(?!\d)")
_LONG_DIGITS_RE = re.compile(r"\d{10,}")
# Foreign identifiers (PHI minimisation): US SSN, NHS number,
# UK postcode, insurance/member IDs in context, intl phone formats.
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_NHS_RE = re.compile(r"\b\d{3}\s\d{3}\s\d{4}\b")
_UK_POSTCODE_RE = re.compile(
    r"\b[A-Za-z]{1,2}\d[A-Za-z\d]?\s?\d[A-Za-z]{2}\b")
_MEMBER_ID_RE = re.compile(
    r"\b(member|insurance|policy|subscriber)\s*(id|number|no\.?)?"
    r"(\s*(is|:)?\s*)([A-Za-z0-9-]{6,})\b", re.IGNORECASE)
_INTL_PHONE_RE = re.compile(
    r"\+\d{1,3}[\s(-]?\d{2,4}[)\s-]?\d{3,4}[\s-]?\d{3,4}\b")


def _mask_phone_match(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    if len(digits) <= 4:
        return "****"
    return "*" * (len(digits) - 4) + digits[-4:]


def redact_pii(text: str) -> str:
    """Redact PII from free text before transcript/log display.

    Emails become ``[email redacted]``; OTP-like codes in context
    become ``[code redacted]``; phone numbers keep only the last
    four digits so staff can still recognise a callback number
    without the full number sitting in every transcript.
    """
    if not text:
        return text or ""
    redacted = _EMAIL_RE.sub("[email redacted]", text)
    redacted = _SSN_RE.sub("[id redacted]", redacted)
    redacted = _NHS_RE.sub("[id redacted]", redacted)
    redacted = _MEMBER_ID_RE.sub(
        lambda m: f"{m.group(1)} {m.group(2) or 'id'}"
                  f"{m.group(3)}[id redacted]", redacted)
    redacted = _UK_POSTCODE_RE.sub("[postcode redacted]", redacted)
    redacted = _CODE_CONTEXT_RE.sub(
        lambda m: f"{m.group(1)}{m.group(2)}[code redacted]", redacted)
    redacted = _INTL_PHONE_RE.sub(_mask_phone_match, redacted)
    redacted = _PHONE_RE.sub(_mask_phone_match, redacted)
    redacted = _LONG_DIGITS_RE.sub(_mask_phone_match, redacted)
    return redacted


def redact_transcript(transcript: list[dict]) -> list[dict]:
    """Return a redacted copy of a transcript; never mutate input."""
    out: list[dict] = []
    for turn in transcript or []:
        copied = dict(turn)
        if isinstance(copied.get("text"), str):
            copied["text"] = redact_pii(copied["text"])
        out.append(copied)
    return out
