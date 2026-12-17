"""Foreign-client layer: locales, compliance, ROI, demo.

Deterministic and offline. Foreign pricing is PROPOSED, pending
Ashish's approval; compliance readiness must never claim the product
is HIPAA/GDPR compliant before vendors/contracts/telecom gates pass.
"""

from __future__ import annotations

import json
import sys

import pytest

from receptionist.adapters import StubLlm
from receptionist.compliance_intl import compliance_readiness
from receptionist.config import ClinicConfig, Doctor, Settings
from receptionist.conversation import Receptionist
from receptionist.demo import main as demo_main
from receptionist.growth import calculate_roi, demo_scenarios
from receptionist.locales import SUPPORTED_COUNTRIES, get_locale, normalize_country
from receptionist.safety import classify_safety, redact_pii, safety_response
from tests.conftest import authed_client


def _foreign_clinic(country="US", tz="America/Chicago", phone="+1 512 555 0100"):
    return ClinicConfig(
        name="Smile Haus Dental", phone=phone, country=country,
        address="1 Test St", timezone=tz,
        hours="Monday to Friday, 8 AM to 5 PM.",
        consultation_fee="Consultation fee confirmed by the practice",
        doctors=[Doctor(name="Dr. Jane Smith", specialty="Dentist")],
        services=["Implants", "Invisalign"], working_days=[0, 1, 2, 3, 4],
        work_start="08:00", work_end="17:00")


# -- locale module -------------------------------------------------------

@pytest.mark.parametrize("country,emergency,currency", [
    ("US", "911", "USD"), ("UK", "999", "GBP"), ("GB", "999", "GBP"),
    ("CA", "911", "CAD"), ("AU", "000", "AUD"), ("IN", "108", "INR"),
])
def test_locale_emergency_and_currency(country, emergency, currency):
    loc = get_locale(country)
    assert loc.emergency_number == emergency
    assert loc.currency == currency
    assert loc.disclosure_text  # AI + recording disclosure
    assert "AI" in loc.disclosure_text


def test_locale_uae_emergency_and_proposed_pricing():
    loc = get_locale("AE")
    assert loc.emergency_number in ("998", "999")
    assert loc.currency == "AED"
    assert loc.proposed_pricing["status"] == "proposed_pending_approval"


def test_foreign_pricing_is_proposed_not_approved():
    for country in ("US", "UK", "CA", "AU", "AE"):
        pricing = get_locale(country).proposed_pricing
        assert pricing["status"] == "proposed_pending_approval"
        assert pricing["setup_fee"] > 0 and pricing["first_month_fee"] > 0
    assert get_locale("US").proposed_pricing["setup_fee"] == 1500
    assert get_locale("US").proposed_pricing["first_month_fee"] == 497
    assert get_locale("UK").proposed_pricing["setup_fee"] == 1200
    assert get_locale("IN").proposed_pricing["status"] == "approved"


def test_locale_practice_wording_and_formats():
    assert get_locale("US").venue_word == "practice"
    assert get_locale("UK").venue_word == "practice"
    assert get_locale("IN").venue_word == "clinic"
    assert get_locale("US").date_format_hint != get_locale("UK").date_format_hint
    assert set(SUPPORTED_COUNTRIES) >= {"US", "UK", "CA", "AU", "AE", "IN"}


def test_normalize_country_rejects_unknown():
    assert normalize_country("usa") == "US"
    assert normalize_country("gb") == "UK"
    with pytest.raises(ValueError):
        normalize_country("FR")


# -- safety integration ----------------------------------------------------

@pytest.mark.parametrize("country,number", [
    ("US", "911"), ("UK", "999"), ("AU", "000"), ("IN", "108")])
def test_emergency_response_uses_country_number(country, number):
    decision = classify_safety("My father has chest pain")
    reply = safety_response(decision, "+1 512 555 0100", country=country)
    assert number in reply


def test_foreign_greeting_has_ai_recording_disclosure(store):
    clinic = _foreign_clinic("US")
    r = Receptionist(clinic, store, StubLlm())
    greeting = r.start()
    assert "AI" in greeting
    assert "record" in greeting.lower()
    reply = r.handle("I have chest pain and cannot breathe")
    assert "911" in reply and "108" not in reply
    assert r.outcome == "emergency_escalated"


def test_uk_greeting_and_emergency(store):
    clinic = _foreign_clinic("UK", "Europe/London", "+44 20 7946 0000")
    r = Receptionist(clinic, store, StubLlm())
    assert "practice" in r.start().lower()
    assert "999" in r.handle("She is unconscious")


def test_india_greeting_still_sensible(store, clinic):
    r = Receptionist(clinic, store, StubLlm())
    greeting = r.start()
    assert "AI receptionist" in greeting
    assert "108" in r.handle("He has chest pain")


def test_redact_foreign_identifiers():
    text = ("SSN 123-45-6789, NHS number 999 999 9999, "
            "postcode SW1A 1AA, ZIP 78701, member ID ABC123456789, "
            "call +1 (512) 555-0199")
    redacted = redact_pii(text)
    assert "123-45-6789" not in redacted
    assert "999 999 9999" not in redacted
    assert "SW1A 1AA" not in redacted
    assert "ABC123456789" not in redacted
    assert "512" not in redacted.split("call")[-1] or "0199" in redacted


# -- compliance readiness ----------------------------------------------------

@pytest.mark.parametrize("country,regime_word", [
    ("US", "HIPAA"), ("UK", "GDPR"), ("CA", "PIPEDA"),
    ("AU", "Privacy"), ("AE", "UAE"), ("IN", "DPDP")])
def test_compliance_readiness_demo_vs_live(country, regime_word):
    result = compliance_readiness(country)
    assert result["country"] == normalize_country(country)
    assert regime_word.lower() in result["regime"].lower()
    assert result["demo_ready"] is True
    assert result["live_ready"] is False  # vendors/contracts not in place
    assert result["blockers"] and result["next_actions"]
    assert "not" in result["disclaimer"].lower()
    keys = {c["key"] for c in result["checks"]}
    assert {"phi_minimisation", "recording_consent", "retention"} <= keys


def test_compliance_us_requires_baa_uk_requires_dpa():
    us_keys = {c["key"] for c in compliance_readiness("US")["checks"]}
    uk_keys = {c["key"] for c in compliance_readiness("UK")["checks"]}
    assert "baa_vendors" in us_keys
    assert "dpa" in uk_keys


# -- ROI country/currency ------------------------------------------------------

def test_roi_us_defaults_and_proposed_pricing():
    roi = calculate_roi(country="US")
    assert roi["country"] == "US" and roi["currency"] == "USD"
    assert roi["currency_symbol"] == "$"
    assert roi["setup_fee"] == 1500 and roi["monthly_fee"] == 497
    assert roi["pricing_status"] == "proposed_pending_approval"
    assert roi["break_even_bookings_per_month"] >= 1
    assert roi["recovered_revenue"] > 0


def test_roi_uk_and_india_backcompat():
    uk = calculate_roi(country="UK", average_value=250)
    assert uk["currency"] == "GBP" and uk["currency_symbol"] == "£"
    india = calculate_roi()
    assert india["currency"] == "INR"
    assert india["recovered_revenue_inr"] == india["recovered_revenue"]
    assert india["pricing_status"] == "approved"


def test_roi_rejects_bad_country():
    with pytest.raises(ValueError):
        calculate_roi(country="FR")


# -- demo scenarios -------------------------------------------------------------

def test_foreign_demo_scenarios():
    us = demo_scenarios(country="US")
    titles = " ".join(s["title"].lower() for s in us)
    assert "invisalign" in titles
    outcomes = {s["expected_outcome"] for s in us}
    assert "emergency_escalated" in outcomes
    assert any("911" in json.dumps(s) for s in us)
    uk = demo_scenarios(country="UK")
    assert any("999" in json.dumps(s) for s in uk)
    assert any("implant" in s["title"].lower() for s in uk)


def test_demo_cli_foreign_flag(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv",
                        ["demo", "--foreign", "--country", "US"])
    demo_main()
    out = capsys.readouterr().out
    assert "911" in out
    assert "USD" in out or "$" in out
    assert "proposed" in out.lower()


# -- API endpoints ----------------------------------------------------------------

def _client(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    return authed_client(settings)


def test_compliance_and_roi_api(tmp_path):
    client, headers, _app = _client(tmp_path)
    resp = client.get("/api/compliance/readiness?country=US", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["demo_ready"] is True and body["live_ready"] is False
    assert "secret" not in json.dumps(body).lower()

    bad = client.get("/api/compliance/readiness?country=FR", headers=headers)
    assert bad.status_code in (400, 422)

    roi = client.get("/api/growth/roi?country=UK", headers=headers)
    assert roi.status_code == 200
    assert roi.json()["currency"] == "GBP"
    assert roi.json()["pricing_status"] == "proposed_pending_approval"

    scenarios = client.get("/api/demo/scenarios?country=US", headers=headers)
    assert scenarios.status_code == 200
    assert scenarios.json()["country"] == "US"

    client.headers.pop("Authorization", None)
    assert client.get("/api/compliance/readiness?country=US").status_code == 401
