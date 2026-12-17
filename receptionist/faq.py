"""Clinic FAQs — answered deterministically from the clinic config.

The receptionist answers these WITHOUT calling the LLM: a patient
asking "what time do you close?" must get the clinic's real hours,
never a hallucinated guess. The LLM is only used for understanding
what the patient wants, never for inventing clinic facts.
"""

from __future__ import annotations

from .config import ClinicConfig

# (intent, keywords) — first match wins.
_RULES: list[tuple[str, list[str]]] = [
    ("hours", ["hour", "open", "close", "closing", "timing", "when are you",
               "what time"]),
    ("location", ["where", "location", "address", "direction", "reach",
                  "how to get", "situated"]),
    ("services", ["service", "services", "treatment", "treatments",
                  "what do you do", "facilities", "test", "tests",
                  "vaccination", "vaccin", "ecg", "checkup"]),
    ("doctors", ["doctor", "doctors", "physician", "pediatrician",
                 "specialist", "who is", "dr."]),
    ("fee", ["fee", "fees", "cost", "charge", "charges", "price",
             "how much"]),
    ("phone", ["phone", "number", "contact", "call you", "telephone"]),
]


def answer_faq(text: str, clinic: ClinicConfig) -> str | None:
    """Return the clinic's real answer, or None if this is not an FAQ."""
    lowered = text.lower()
    intent = None
    for name, keywords in _RULES:
        # Substring match: "hours" must hit the "hour" rule, "timings"
        # must hit "timing", etc. These keywords are specific enough
        # that substring matching is safe here.
        if any(k in lowered for k in keywords):
            intent = name
            break
    if intent is None:
        return None

    if intent == "hours":
        return f"We are open {clinic.hours}"
    if intent == "location":
        return f"We are located at {clinic.address}."
    if intent == "services":
        services = ", ".join(clinic.services)
        return f"We offer: {services}."
    if intent == "doctors":
        lines = [f"{d.name} — {d.specialty}" for d in clinic.doctors]
        return "Our doctors are: " + "; ".join(lines) + "."
    if intent == "fee":
        return f"{clinic.consultation_fee}."
    if intent == "phone":
        return f"You can reach us at {clinic.phone}."
    return None  # pragma: no cover - every intent above returns
