"""SMS senders: stub records, Twilio with a mocked HTTP layer."""

from __future__ import annotations

import httpx
import pytest

from receptionist.sms import (
    StubSmsSender,
    TwilioSmsSender,
    build_sms_sender,
)


class FakeResponse:
    def raise_for_status(self):
        return None


def test_stub_sender_records_and_prints(capsys):
    sender = StubSmsSender()
    assert sender.send("9876543210", "hello") is True
    assert sender.sent == [{"phone": "9876543210", "message": "hello"}]
    assert "[SMS to 9876543210] hello" in capsys.readouterr().out


def test_build_sender_without_credentials_is_stub(monkeypatch):
    for key in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
                "TWILIO_FROM_NUMBER"):
        monkeypatch.delenv(key, raising=False)
    assert isinstance(build_sms_sender(), StubSmsSender)


def test_twilio_sender_requires_all_three_vars(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC123")
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("TWILIO_FROM_NUMBER", raising=False)
    with pytest.raises(RuntimeError, match="TWILIO_AUTH_TOKEN"):
        TwilioSmsSender()


def test_twilio_sender_posts_to_twilio(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC123")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+10000000000")
    seen = {}

    def fake_post(url, auth=None, data=None, timeout=None):
        seen["url"] = url
        seen["auth"] = auth
        seen["data"] = data
        return FakeResponse()

    monkeypatch.setattr("receptionist.sms.httpx.post", fake_post)
    sender = TwilioSmsSender()
    assert sender.send("+919876543210", "reminder text") is True
    assert seen["url"] == (
        "https://api.twilio.com/2010-04-01/Accounts/AC123/Messages.json")
    assert seen["auth"] == ("AC123", "secret")
    assert seen["data"]["To"] == "+919876543210"
    assert seen["data"]["From"] == "+10000000000"


def test_build_sender_with_credentials_is_twilio(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC123")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+10000000000")
    assert isinstance(build_sms_sender(), TwilioSmsSender)


def test_twilio_sender_http_error_propagates(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC123")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+10000000000")

    def failing_post(*a, **k):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr("receptionist.sms.httpx.post", failing_post)
    with pytest.raises(httpx.ConnectError):
        TwilioSmsSender().send("+919876543210", "hi")
