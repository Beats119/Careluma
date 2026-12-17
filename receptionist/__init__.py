"""Clinic Voice Receptionist — an AI receptionist for small clinics.

Books, cancels and reschedules appointments, answers clinic FAQs,
and sends reminders. Runs offline with a deterministic demo mode;
point it at Ollama for a real local model, and at Twilio for a real
phone number.
"""

from .adapters import StubLlm, build_llm
from .config import Settings
from .conversation import Receptionist
from .db import Store

__all__ = ["Receptionist", "Settings", "Store", "StubLlm", "build_llm"]
__version__ = "1.2.1"
