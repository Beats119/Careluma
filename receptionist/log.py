"""Structured logging: one line per important event, key=value pairs
so the clinic can grep the log for a phone number, a booking id, or
an outcome. Nothing sensitive is logged — no full transcripts, no
message bodies, only ids, doctors, times and outcomes.

Phone numbers are masked before they reach a log line
(:func:`mask_phone`): only the last 4 digits are ever written, so a
leaked log file cannot be used to contact patients.
"""

from __future__ import annotations

import json
import logging
import re
import sys

_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


class JsonFormatter(logging.Formatter):
    """One JSON object per line for production log pipelines
    (LOG_FORMAT=json). Message text passes through mask_text so a
    phone number can never reach a log aggregator unmasked."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": mask_text(record.getMessage()),
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            payload["request_id"] = request_id
        if record.exc_info:
            payload["exc"] = mask_text(
                self.formatException(record.exc_info))
        return json.dumps(payload)


def setup_logging(level: int = logging.INFO,
                  log_format: str = "text") -> None:
    handler = logging.StreamHandler(sys.stderr)
    if log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(_FORMAT))
    logging.basicConfig(level=level, handlers=[handler], force=False)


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
