"""Country/locale configuration for foreign-first sales.

One small, explainable table drives emergency numbers, currency,
disclosure wording, venue wording ("practice" vs "clinic") and
founding pilot pricing per country, approved by Ashish on
2026-12-18 as a reasonable deal for early clinics.
"""

from __future__ import annotations

from dataclasses import dataclass, field

_ALIASES = {"USA": "US", "GB": "UK", "UAE": "AE", "INDIA": "IN"}


def normalize_country(country: str | None) -> str:
    code = (country or "IN").strip().upper()
    code = _ALIASES.get(code, code)
    if code not in _LOCALES:
        raise ValueError(
            f"Unsupported country {country!r}; supported: "
            f"{', '.join(sorted(_LOCALES))}.")
    return code


@dataclass(frozen=True)
class Locale:
    country: str
    country_name: str
    currency: str
    currency_symbol: str
    emergency_number: str
    venue_word: str  # practice (foreign) | clinic (India)
    date_format_hint: str
    time_format_hint: str
    phone_example: str
    timezone_examples: tuple[str, ...]
    compliance_regime: str
    disclosure_text: str
    default_average_case_value: float
    proposed_pricing: dict = field(default_factory=dict)
    # Default call-log/transcript retention for the country (days).
    # 90 everywhere for now: that is the existing written policy
    # (compliance.RETENTION_DAYS); a clinic may override it in
    # config (clinic.retention_days) once its own agreement says so.
    default_retention_days: int = 90

    def as_dict(self) -> dict:
        return {
            "country": self.country,
            "country_name": self.country_name,
            "currency": self.currency,
            "currency_symbol": self.currency_symbol,
            "emergency_number": self.emergency_number,
            "venue_word": self.venue_word,
            "date_format_hint": self.date_format_hint,
            "time_format_hint": self.time_format_hint,
            "phone_example": self.phone_example,
            "timezone_examples": list(self.timezone_examples),
            "compliance_regime": self.compliance_regime,
            "disclosure_text": self.disclosure_text,
            "default_average_case_value": self.default_average_case_value,
            "proposed_pricing": dict(self.proposed_pricing),
            "default_retention_days": self.default_retention_days,
        }


def _pricing(currency, setup, first_month, status="proposed_pending_approval"):
    return {"currency": currency, "setup_fee": setup,
            "first_month_fee": first_month,
            "setup_advance": round(setup / 2, 2), "status": status}


_DISCLOSURE = (
    "As an AI, I am not a clinician. This call may be "
    "recorded and transcribed for booking and quality purposes. "
    "Please do not share sensitive medical or insurance details "
    "unless the practice asks you to.")

_LOCALES: dict[str, Locale] = {
    "US": Locale(
        "US", "United States", "USD", "$", "911", "practice",
        "MM/DD/YYYY", "12-hour (e.g. 2:30 PM)", "+1 (512) 555-0100",
        ("America/New_York", "America/Chicago", "America/Denver",
         "America/Los_Angeles"),
        "HIPAA (US health privacy)", _DISCLOSURE, 350,
        _pricing("USD", 997, 397, status="approved")),
    "UK": Locale(
        "UK", "United Kingdom", "GBP", "£", "999", "practice",
        "DD/MM/YYYY", "12-hour (e.g. 2:30 pm)", "+44 20 7946 0000",
        ("Europe/London",),
        "UK GDPR + PECR", _DISCLOSURE, 250,
        _pricing("GBP", 797, 327, status="approved")),
    "CA": Locale(
        "CA", "Canada", "CAD", "CA$", "911", "practice",
        "YYYY-MM-DD", "12-hour (e.g. 2:30 p.m.)", "+1 (416) 555-0100",
        ("America/Toronto", "America/Vancouver"),
        "PIPEDA / provincial privacy + CASL", _DISCLOSURE, 450,
        _pricing("CAD", 1350, 549, status="approved")),
    "AU": Locale(
        "AU", "Australia", "AUD", "A$", "000", "practice",
        "DD/MM/YYYY", "12-hour (e.g. 2:30 pm)", "+61 2 5550 0100",
        ("Australia/Sydney", "Australia/Melbourne", "Australia/Perth"),
        "Privacy Act / Australian Privacy Principles", _DISCLOSURE, 500,
        _pricing("AUD", 1550, 649, status="approved")),
    "AE": Locale(
        "AE", "United Arab Emirates", "AED", "AED ", "998", "clinic",
        "DD/MM/YYYY", "12-hour (e.g. 2:30 PM)", "+971 4 555 0100",
        ("Asia/Dubai",),
        "UAE health-data + telecom rules", _DISCLOSURE, 1200,
        _pricing("AED", 3700, 1499, status="approved")),
    "IN": Locale(
        "IN", "India", "INR", "₹", "108", "clinic",
        "DD/MM/YYYY", "12-hour (e.g. 2:30 PM)", "+91 98765 43210",
        ("Asia/Kolkata",),
        "DPDP Act + TRAI/DLT", _DISCLOSURE, 1200,
        _pricing("INR", 15000, 5000, status="approved")),
}

SUPPORTED_COUNTRIES = tuple(_LOCALES)


def get_locale(country: str | None = "IN") -> Locale:
    return _LOCALES[normalize_country(country)]
