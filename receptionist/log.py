"""Structured logging: one line per important event, key=value pairs
so the clinic can grep the log for a phone number, a booking id, or
an outcome. Nothing sensitive is logged — no full transcripts, no
message bodies, only ids, doctors, times and outcomes.

Phone numbers are masked before they reach a log line
(:func:`mask_phone`): only the last 4 digits are ever written, so a
leaked log file cannot be used to contact patients.
"""

from __future__ import annotations

import logging
import re
import sys

_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format=_FORMAT, stream=sys.stderr,
                        force=False)


def mask_phone(phone: str | None) -> str:
    """Mask a phone number for logs: ``9876543210`` -> ``******3210``.
    Short/empty values become ``****`` — never the real number."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) <= 4:
        return "****"
    return "*" * (len(digits) - 4) + digits[-4:]


def mask_text(text: str) -> str:
    """Mask phone-like digit runs inside free text (transcripts,
    webhook payloads, error messages) before they reach a log line:
    any run of 10+ digits keeps only its last 4 digits. Shorter
    digit runs (times, slot numbers) are left alone — they are not
    callable numbers."""
    def _mask(match: re.Match) -> str:
        digits = match.group(0)
        return "*" * (len(digits) - 4) + digits[-4:]

    return re.sub(r"\d{10,}", _mask, text or "")
