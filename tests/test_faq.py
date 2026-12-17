"""FAQs must be answered from the clinic config — never invented."""

from __future__ import annotations

from receptionist.faq import answer_faq


def test_hours(clinic):
    answer = answer_faq("What are your hours?", clinic)
    assert answer is not None
    assert "Monday to Saturday" in answer
    assert "9:00 AM" in answer


def test_location(clinic):
    answer = answer_faq("Where are you located?", clinic)
    assert answer is not None
    assert "1 Test Road" in answer


def test_services(clinic):
    answer = answer_faq("What services do you offer?", clinic)
    assert answer is not None
    assert "Vaccination" in answer
    assert "Blood tests" in answer


def test_doctors(clinic):
    answer = answer_faq("Which doctors are available?", clinic)
    assert answer is not None
    assert "Dr. Ananya Rao" in answer
    assert "General Physician" in answer
    assert "Dr. Vikram Shah" in answer


def test_fee(clinic):
    answer = answer_faq("How much does a consultation cost?", clinic)
    assert answer is not None
    assert "Rs. 500" in answer


def test_phone(clinic):
    answer = answer_faq("What is your phone number?", clinic)
    assert answer is not None
    assert "+91 90000 00000" in answer


def test_non_faq_returns_none(clinic):
    assert answer_faq("I want to book an appointment", clinic) is None
    assert answer_faq("blargh wibble", clinic) is None
