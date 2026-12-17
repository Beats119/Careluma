"""Per-country compliance readiness — honest demo vs live gates.

This engine never claims compliance. ``demo_ready`` means a safe
demo with no real patient data can be shown. ``live_ready`` stays
False until vendor contracts (BAA/DPA), telecom, retention and
incident processes are actually in place and evidenced.
"""

from __future__ import annotations

from types import SimpleNamespace

from .locales import get_locale, normalize_country
from .retention import retention_policy


def consent_disclosure_status(country: str = "IN",
                              disclosure_enabled: bool | None = None
                              ) -> dict:
    """Effective AI/recording disclosure config for one clinic:
    ``enabled`` is what callers actually hear (None in config means
    the locale default, which is on); ``configured`` says whether
    the clinic set it explicitly. Turning it off needs legal
    sign-off — readiness flags that as blocked."""
    locale = get_locale(country)
    return {
        "country": locale.country,
        "enabled": disclosure_enabled is not False,
        "configured": disclosure_enabled is not None,
        "disclosure_text": locale.disclosure_text,
    }

_COMMON = [
    ("phi_minimisation", "PHI/PII minimisation",
     ("Collect only name, phone, reason category and slot; no diagnosis, "
     "insurance IDs or sensitive history in the AI flow.")),
    ("recording_consent", "Recording/AI disclosure",
     ("AI + recording disclosure at call start; consent rules checked "
     "for the practice's jurisdiction.")),
    ("retention", "Retention + deletion",
     ("Owner-triggered purge exists in product (dry-run + execute, "
     "audited); written retention period and deletion/export path "
     "agreed with the practice before live patient data.")),
    ("access_logs", "Access control + audit logs",
     ("Role-based access, per-practice scoping and audit trail "
     "(already in product; verify in deployment).")),
    ("incident_contact", "Incident contact + process",
     ("Named incident contact, breach-notification runbook and "
     "practice notification terms in the contract.")),
    ("telecom_test_call", "Local telephony test call",
     ("Local number/forwarding configured and one real test call "
     "passed in the practice's country.")),
    ("payment_tax", "Payment, tax and FX paperwork",
     ("Payment route from India, export invoicing/GST and FEMA/FIRC "
     "paperwork confirmed with CA/bank.")),
]

_COUNTRY_EXTRA = {
    "US": [
        ("baa_vendors", "HIPAA BAAs with vendors",
         ("Signed BAAs with telephony, AI/STT/TTS and hosting vendors "
         "that touch PHI; HIPAA-eligible configuration evidenced.")),
        ("state_recording_law", "State recording-consent law",
         ("One-party vs two-party consent checked per practice state; "
         "disclosure wording approved.")),
    ],
    "UK": [
        ("dpa", "UK GDPR DPA with practice",
         ("Data processing agreement, lawful basis, subprocessor list "
         "and data-subject rights process signed.")),
        ("data_residency", "Residency / transfer terms",
         "UK/EEA hosting or valid transfer mechanism documented."),
        ("pecr_outreach", "PECR-safe outreach",
         "B2B outreach basis documented; opt-out honoured."),
    ],
    "CA": [
        ("dpa", "Privacy agreement (PIPEDA/provincial)",
         "Practice agreement, safeguards and breach process signed."),
        ("casl_outreach", "CASL-safe outreach",
         "Consent basis for electronic messages documented."),
    ],
    "AU": [
        ("dpa", "Privacy Act / APPs agreement",
         "Practice agreement, APP safeguards and breach process signed."),
        ("spam_act_outreach", "Spam Act-safe outreach",
         "Consent/identification/unsubscribe rules followed."),
    ],
    "AE": [
        ("dpa", "UAE health-data agreement",
         ("Local health-data and telecom requirements confirmed with "
         "the clinic and counsel.")),
        ("whatsapp_consent", "WhatsApp consent",
         "WhatsApp only where business-listed/consented."),
    ],
    "IN": [
        ("dpa", "DPDP consent + notice",
         "Patient notice/consent and grievance contact documented."),
        ("dlt_registration", "TRAI/DLT + Plivo approval",
         "Clinic's own approved Plivo application and DLT templates."),
    ],
}


def compliance_readiness(country: str = "US",
                         disclosure_enabled: bool | None = None,
                         retention_days: int | None = None) -> dict:
    code = normalize_country(country)
    locale = get_locale(code)
    checks = []
    for key, label, detail in _COUNTRY_EXTRA.get(code, []) + _COMMON:
        # Product features exist for disclosure/minimisation/audit;
        # contracts and live proof do not. Mark honestly.
        status = ("in_product_verify_live" if key in (
            "phi_minimisation", "recording_consent", "access_logs")
            else "blocker")
        checks.append({"key": key, "label": label,
                       "status": status, "detail": detail})
    blockers = [c["label"] for c in checks if c["status"] == "blocker"]
    return {
        "country": code,
        "country_name": locale.country_name,
        "regime": locale.compliance_regime,
        "demo_ready": True,
        "live_ready": False,
        # The clinic's actual config, surfaced next to the gates:
        # disclosure on/off + wording, and the effective retention
        # period (clinic override or country default). The purge
        # mechanism exists in product; the written agreement with
        # the practice is still a live blocker below.
        "consent_disclosure": consent_disclosure_status(
            code, disclosure_enabled),
        "retention": retention_policy(SimpleNamespace(
            country=code, retention_days=retention_days)),
        "checks": checks,
        "blockers": blockers,
        "next_actions": [
            "Demo with fictional data only; collect no real PHI.",
            "Confirm vendor BAA/DPA availability before quoting go-live.",
            ("Agree retention, incident contact and subprocessor list "
            "with the practice in writing."),
            "Configure local telephony and pass one real test call.",
            "Confirm payment/tax/FX paperwork before first invoice.",
        ],
        "disclaimer": (
            "Not a compliance certification: this product is not "
            f"{locale.compliance_regime} compliant for live patient "
            "data until the blockers above are completed and evidenced."),
    }
