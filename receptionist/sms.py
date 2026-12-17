"""SMS sending. The reminder job calls this interface; what sits
behind it is swappable.

- StubSmsSender (default): prints the message and records it. The demo
  and tests use this — no phone network, no cost, no credentials.
- TwilioSmsSender: real sending via Twilio's REST API. Needs
  TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER in the
  environment. Untested against a live Twilio account — verify with a
  single real number before turning reminders on for patients.
"""

from __future__ import annotations

import os
from typing import Protocol

import httpx


class SmsSender(Protocol):
    def send(self, phone: str, message: str) -> bool:
        """Send one SMS. Returns True if it was accepted for delivery."""
        ...


class StubSmsSender:
    """Prints instead of sending, and keeps a record for tests/demo."""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, phone: str, message: str) -> bool:
        self.sent.append({"phone": phone, "message": message})
        print(f"[SMS to {phone}] {message}")
        return True


class TwilioSmsSender:
    """Real Twilio SMS. Credentials come from the environment only —
    never from the code or the config file."""

    def __init__(self) -> None:
        missing = [k for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
                               "TWILIO_FROM_NUMBER")
                   if not os.getenv(k)]
        if missing:
            raise RuntimeError(
                "Twilio SMS needs these environment variables set: "
                + ", ".join(missing) + "."
            )
        self.account_sid = os.environ["TWILIO_ACCOUNT_SID"]
        self.auth_token = os.environ["TWILIO_AUTH_TOKEN"]
        self.from_number = os.environ["TWILIO_FROM_NUMBER"]

    def send(self, phone: str, message: str) -> bool:
        response = httpx.post(
            f"https://api.twilio.com/2010-04-01/Accounts/"
            f"{self.account_sid}/Messages.json",
            auth=(self.account_sid, self.auth_token),
            data={"From": self.from_number, "To": phone, "Body": message},
            timeout=30,
        )
        response.raise_for_status()
        return True


def build_sms_sender() -> SmsSender:
    """Twilio sender when credentials are present, stub otherwise."""
    if all(os.getenv(k) for k in
           ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER")):
        return TwilioSmsSender()
    return StubSmsSender()
