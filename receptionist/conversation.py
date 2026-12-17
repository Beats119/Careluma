"""The conversation engine: a small, explainable state machine.

Flow for a booking:
    GREET -> ASK_INTENT -> COLLECT_NAME -> COLLECT_PHONE
         -> COLLECT_REASON -> COLLECT_TIME -> CONFIRM -> DONE

Cancellation / reschedule branch off ASK_INTENT and look the patient
up by phone number. FAQ questions are answered immediately, from the
clinic config, and the conversation returns to asking what else the
patient needs.

Design rules:
- The LLM only classifies intent. It never invents clinic facts and
  never decides a booking — every booking goes through the Store,
  which enforces conflicts.
- Every turn is recorded in the transcript and saved to call_logs
  when the call ends, so the clinic can audit what the AI said.
- If the patient says something we do not understand, we say so and
  offer the clinic's phone number instead of guessing.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from .adapters import LlmAdapter
from .config import ClinicConfig
from .db import ConflictError, Store
from .faq import answer_faq
from .log import mask_phone
from .safety import classify_safety, redact_pii, safety_response
from .slots import format_slot, next_available, parse_preferred_time
from .timeutil import now_in

logger = logging.getLogger(__name__)


class Receptionist:
    """One patient call, from greeting to outcome."""

    def __init__(
        self, clinic: ClinicConfig, store: Store, llm: LlmAdapter,
        caller_phone: str = "",
    ):
        self.clinic = clinic
        self.store = store
        self.llm = llm
        self.caller_phone = caller_phone
        self.state = "GREET"
        self.transcript: list[dict] = []
        self.outcome = ""
        # Details collected during the call.
        self.patient_name = ""
        self.phone = caller_phone
        self.reason = ""
        self.doctor = clinic.doctors[0].name if clinic.doctors else ""
        self.preferred_time: datetime | None = None
        self.appointment_id: int | None = None
        self._pending_slots: list[datetime] = []
        self._cancel_after_phone = False
        self._reschedule_after_phone = False
        self._cancel_candidates: list = []
        self._reschedule_candidates: list = []

    # -- public API --------------------------------------------------
    def start(self) -> str:
        """Opening line of the call, with AI/recording disclosure."""
        from .locales import get_locale

        locale = get_locale(getattr(self.clinic, "country", "IN"))
        venue = locale.venue_word
        disclosure = ""
        if getattr(self.clinic, "disclosure_enabled", None) is not False:
            disclosure = f" {locale.disclosure_text}"
        message = (
            f"Hello, thank you for calling {self.clinic.name}. "
            f"I am the {venue}'s AI receptionist.{disclosure} "
            "I can book, cancel or reschedule an appointment, or "
            f"answer questions about the {venue}. "
            "How can I help you today?"
        )
        self.state = "ASK_INTENT"
        logger.info("call_started clinic=%s caller=%s",
                    self.clinic.name,
                    mask_phone(self.caller_phone) or "unknown")
        return self._say(message)

    def handle(self, text: str) -> str:
        """One patient utterance in, one receptionist reply out."""
        text = text.strip()
        if not text:
            return self._say("Sorry, I didn't catch that. Could you repeat it?")
        self.transcript.append(
            {"speaker": "patient", "text": redact_pii(text)})

        # Safety first: emergency / medical-advice / human-handoff
        # language must never be treated as a name, phone number,
        # reason or slot choice.
        safety = classify_safety(text)
        if safety is not None:
            return self._handle_safety(safety)

        # A patient can change their mind mid-booking ("actually,
        # cancel it") — that is an intent, not a name/phone/reason.
        if self.state in ("COLLECT_NAME", "COLLECT_PHONE", "COLLECT_REASON",
                          "COLLECT_TIME", "CONFIRM"):
            from .metrics import timed_llm

            with timed_llm():
                intent = self.llm.classify_intent(text)
            if intent == "cancel":
                self._reset_booking_progress()
                return self._start_cancel()
            if intent == "reschedule":
                self._reset_booking_progress()
                return self._start_reschedule()

        if self.state == "ASK_INTENT":
            return self._handle_intent(text)
        if self.state == "COLLECT_NAME":
            return self._collect_name(text)
        if self.state == "COLLECT_PHONE":
            return self._collect_phone(text)
        if self.state == "COLLECT_REASON":
            return self._collect_reason(text)
        if self.state == "COLLECT_TIME":
            return self._collect_time(text)
        if self.state == "CONFIRM":
            return self._confirm(text)
        if self.state == "CANCEL_PICK":
            return self._cancel_pick(text)
        if self.state == "RESCHEDULE_PICK":
            return self._reschedule_pick(text)
        if self.state == "RESCHEDULE_TIME":
            return self._reschedule_time(text)
        return self._say("Thank you. Is there anything else I can help with?")

    def finish(self) -> str:
        """End the call: persist the transcript and return the outcome."""
        self.store.log_call(self.caller_phone, self.transcript, self.outcome)
        from .metrics import CALL_OUTCOMES

        CALL_OUTCOMES.labels(outcome=self.outcome or "unknown").inc()
        logger.info("call_finished caller=%s outcome=%s turns=%d",
                    mask_phone(self.caller_phone) or "unknown",
                    self.outcome, len(self.transcript))
        return self.outcome

    # -- safety routing ------------------------------------------------
    def _handle_safety(self, decision) -> str:
        """Emergency stops the call flow; medical advice is refused
        with a booking/human path; human request hands off cleanly."""
        reply = safety_response(
            decision, self.clinic.phone,
            country=getattr(self.clinic, "country", "IN"))
        if decision.kind == "emergency":
            self._reset_booking_progress()
            self.state = "DONE"
            self.outcome = "emergency_escalated"
        elif decision.kind == "human_handoff":
            self._reset_booking_progress()
            self.state = "DONE"
            self.outcome = "human_handoff"
        elif decision.kind == "privacy_request":
            self._reset_booking_progress()
            self.state = "ASK_INTENT"
            self.outcome = "privacy_request"
        else:  # medical_advice
            self._reset_booking_progress()
            self.state = "ASK_INTENT"
            self.outcome = "medical_advice_refused"
        logger.info("safety_route kind=%s signals=%s caller=%s",
                    decision.kind, ",".join(decision.signals),
                    mask_phone(self.caller_phone) or "unknown")
        return self._say(reply)

    # -- intent routing ----------------------------------------------
    def _handle_intent(self, text: str) -> str:
        from .metrics import timed_llm

        with timed_llm():
            intent = self.llm.classify_intent(text)
        if intent == "book":
            self.state = "COLLECT_NAME"
            return self._say("Of course, I can book an appointment for you. "
                             "May I have your full name, please?")
        if intent == "cancel":
            return self._start_cancel()
        if intent == "reschedule":
            return self._start_reschedule()
        if intent == "faq":
            answer = answer_faq(text, self.clinic)
            if answer:
                self.outcome = "faq_answered"
                return self._say(answer + " Is there anything else I can "
                                 "help you with?")
            return self._say("I can help with bookings and questions about "
                             "our hours, location, doctors and services. "
                             "What would you like to know?")
        return self._say(
            "I am sorry, I did not understand that. I can book, cancel or "
            "reschedule an appointment, or answer questions about the "
            f"clinic. You can also reach us directly at {self.clinic.phone}."
        )

    # -- booking collection ------------------------------------------
    def _reset_booking_progress(self) -> None:
        """Drop a half-finished booking when the patient changes
        their mind; the phone number is kept — it is needed to look
        up their existing bookings."""
        self.preferred_time = None
        self._pending_slots = []
        self.appointment_id = None
        self.reason = ""

    def _collect_name(self, text: str) -> str:
        # The patient jumped ahead and gave a time instead of a name:
        # remember it and ask for the name again — the time is used
        # later instead of asking twice. (Checked before the
        # digits-only guard: a time has no letters in it either.)
        wanted = parse_preferred_time(text, tz=self.clinic.timezone)
        if wanted is not None:
            self.preferred_time = wanted
            return self._say(f"Got it — {format_slot(wanted)}. "
                             "And your name, please?")
        if not any(ch.isalpha() for ch in text):
            return self._say("That doesn't look like a name. Could you "
                             "tell me your full name, please?")
        self.patient_name = text.title()
        if self.phone:
            self.state = "COLLECT_REASON"
            return self._say(f"Thank you, {self.patient_name}. What is the "
                             "reason for your visit?")
        self.state = "COLLECT_PHONE"
        return self._say(f"Thank you, {self.patient_name}. Could you share "
                         "your mobile number so we can send a reminder?")

    def _collect_phone(self, text: str) -> str:
        digits = "".join(ch for ch in text if ch.isdigit())
        if len(digits) < 10:
            return self._say("That number looks too short. Could you repeat "
                             "your 10-digit mobile number?")
        self.phone = digits[-10:]
        if self._cancel_after_phone:
            self._cancel_after_phone = False
            return self._pick_for_cancel()
        if self._reschedule_after_phone:
            self._reschedule_after_phone = False
            return self._pick_for_reschedule()
        self.state = "COLLECT_REASON"
        return self._say("Thank you. What is the reason for your visit?")

    def _collect_reason(self, text: str) -> str:
        self.reason = text
        doctor = self.clinic.find_doctor(text)
        if doctor:
            self.doctor = doctor.name
        if self.preferred_time is not None:
            # The patient already gave a time before their name.
            return self._offer_for_time(self.preferred_time)
        self.state = "COLLECT_TIME"
        return self._say(
            "When would you like to come in? For example, "
            "'tomorrow at 10:30' or 'Friday at 4pm'."
        )

    def _collect_time(self, text: str) -> str:
        wanted = parse_preferred_time(text, tz=self.clinic.timezone)
        if wanted is None:
            return self._say("I couldn't understand that time. Could you say "
                             "it again, for example 'tomorrow at 10:30'?")
        return self._offer_for_time(wanted)

    def _offer_for_time(self, wanted) -> str:
        """Offer slots for a requested time (from _collect_time, or a
        time the patient gave early). Sets CONFIRM when slots exist,
        COLLECT_TIME when the patient must pick again."""
        self.state = "COLLECT_TIME"
        if wanted < now_in(self.clinic.timezone):
            return self._say("That time is in the past. Could you choose a "
                             "future time, for example 'tomorrow at 10:30'?")
        if wanted.date().weekday() not in self.clinic.working_days:
            self._pending_slots = next_available(
                self.clinic, self.store, self.doctor, start_from=wanted)
            if not self._pending_slots:
                return self._say(
                    f"We are closed on {wanted.strftime('%A')}s. I could "
                    "not find a free slot in the next week — please call "
                    f"the clinic at {self.clinic.phone}.")
            self.state = "CONFIRM"
            return self._say(
                f"We are closed on {wanted.strftime('%A')}s. "
                + self._slot_offer_text())
        self.preferred_time = wanted
        self._pending_slots = self._offer_slots(wanted)
        if not self._pending_slots:
            return self._say(
                f"I am sorry, {self.doctor} has no free slot around "
                f"{format_slot(wanted)}. Would you like another day? "
                "Please tell me a day and time.")
        self.state = "CONFIRM"
        return self._say(self._slot_offer_text())

    def _offer_slots(self, wanted: datetime) -> list[datetime]:
        """The requested slot if free, else the nearest free ones."""
        slot_end = wanted + timedelta(minutes=self.clinic.slot_minutes)
        if not self.store._overlaps(self.doctor, wanted, slot_end):
            return [wanted]
        return next_available(self.clinic, self.store, self.doctor,
                              start_from=wanted)

    def _slot_offer_text(self) -> str:
        options = "; ".join(
            f"{i + 1}. {format_slot(s)}"
            for i, s in enumerate(self._pending_slots[:3])
        )
        return (f"For {self.doctor}, I have these times: {options}. "
                "Please reply with the number of the time you prefer.")

    def _confirm(self, text: str) -> str:
        choice = text.strip().lower()
        if choice in ("yes", "yeah", "confirm", "ok", "okay", "correct"):
            slot = self._pending_slots[0]
            return self._book(slot)
        if choice.isdigit():
            index = int(choice) - 1
            if 0 <= index < len(self._pending_slots):
                return self._book(self._pending_slots[index])
        if choice in ("no", "cancel", "stop"):
            self.state = "DONE"
            self.outcome = "booking_declined"
            return self._say("No problem. I have not booked anything. "
                             "Thank you for calling.")
        return self._say("Please reply 'yes' to confirm, or the number of "
                         "the time you prefer.")

    def _book(self, slot: datetime) -> str:
        end = slot + timedelta(minutes=self.clinic.slot_minutes)
        try:
            appt = self.store.create_appointment(
                patient_name=self.patient_name, phone=self.phone,
                doctor=self.doctor, reason=self.reason,
                start=slot, end=end,
            )
        except ConflictError:
            self.state = "COLLECT_TIME"
            self._pending_slots = next_available(
                self.clinic, self.store, self.doctor, start_from=slot)
            return self._say("I am sorry, that slot was just taken. "
                             + self._slot_offer_text())
        self.appointment_id = appt.id
        self.state = "DONE"
        self.outcome = "booked"
        return self._say(
            f"Done! Your appointment with {self.doctor} is confirmed for "
            f"{format_slot(slot)}. We will send a reminder to {self.phone} "
            "before your visit. Thank you for calling "
            f"{self.clinic.name}."
        )

    # -- cancellation -------------------------------------------------
    def _start_cancel(self) -> str:
        if not self.phone:
            self.state = "COLLECT_PHONE"
            self.outcome = ""
            self._cancel_after_phone = True
            return self._say("I can cancel your appointment. Could you share "
                             "the mobile number you booked with?")
        return self._pick_for_cancel()

    def _pick_for_cancel(self) -> str:
        bookings = self.store.find_by_phone(self.phone)
        if not bookings:
            self.state = "DONE"
            self.outcome = "cancel_not_found"
            return self._say("I could not find any active booking under that "
                             "number. Please check the number or call the "
                             f"clinic at {self.clinic.phone}.")
        if len(bookings) == 1:
            return self._cancel_one(bookings[0])
        self._cancel_candidates = bookings
        self.state = "CANCEL_PICK"
        options = "; ".join(
            f"{i + 1}. {b.doctor}, {format_slot(b.start)}"
            for i, b in enumerate(bookings)
        )
        return self._say(f"I found {len(bookings)} bookings: {options}. "
                         "Please reply with the number of the one to cancel.")

    def _cancel_one(self, appt) -> str:
        self.store.cancel_appointment(appt.id)
        self.state = "DONE"
        self.outcome = "cancelled"
        return self._say(f"Done. Your appointment with {appt.doctor} on "
                         f"{format_slot(appt.start)} has been cancelled. "
                         "Thank you for letting us know.")

    def _cancel_pick(self, text: str) -> str:
        if text.strip().isdigit():
            index = int(text.strip()) - 1
            if 0 <= index < len(self._cancel_candidates):
                return self._cancel_one(self._cancel_candidates[index])
        return self._say("Please reply with the number of the booking "
                         "you want to cancel.")

    # -- rescheduling --------------------------------------------------
    def _start_reschedule(self) -> str:
        if not self.phone:
            self.state = "COLLECT_PHONE"
            self._reschedule_after_phone = True
            return self._say("I can move your appointment. Could you share "
                             "the mobile number you booked with?")
        return self._pick_for_reschedule()

    def _pick_for_reschedule(self) -> str:
        bookings = self.store.find_by_phone(self.phone)
        if not bookings:
            self.state = "DONE"
            self.outcome = "reschedule_not_found"
            return self._say("I could not find any active booking under that "
                             "number. Please check the number or call the "
                             f"clinic at {self.clinic.phone}.")
        if len(bookings) == 1:
            self.appointment_id = bookings[0].id
            self.state = "RESCHEDULE_TIME"
            return self._say(f"Your appointment is with {bookings[0].doctor} "
                             f"on {format_slot(bookings[0].start)}. What new "
                             "day and time would you like?")
        self._reschedule_candidates = bookings
        self.state = "RESCHEDULE_PICK"
        options = "; ".join(
            f"{i + 1}. {b.doctor}, {format_slot(b.start)}"
            for i, b in enumerate(bookings)
        )
        return self._say(f"I found {len(bookings)} bookings: {options}. "
                         "Please reply with the number of the one to move.")

    def _reschedule_pick(self, text: str) -> str:
        if text.strip().isdigit():
            index = int(text.strip()) - 1
            if 0 <= index < len(self._reschedule_candidates):
                appt = self._reschedule_candidates[index]
                self.appointment_id = appt.id
                self.state = "RESCHEDULE_TIME"
                return self._say(
                    f"Your appointment is with {appt.doctor} on "
                    f"{format_slot(appt.start)}. What new day and time "
                    "would you like?")
        return self._say("Please reply with the number of the booking "
                         "you want to move.")

    def _reschedule_time(self, text: str) -> str:
        wanted = parse_preferred_time(text, tz=self.clinic.timezone)
        if wanted is None:
            return self._say("I couldn't understand that time. Could you say "
                             "it again, for example 'tomorrow at 10:30'?")
        if wanted < now_in(self.clinic.timezone):
            return self._say("That time is in the past. Could you choose a "
                             "future time, for example 'tomorrow at 10:30'?")
        if wanted.date().weekday() not in self.clinic.working_days:
            return self._say(
                f"We are closed on {wanted.strftime('%A')}s. Please choose "
                "another day and time.")
        appt = self.store.get_appointment(self.appointment_id)  # type: ignore[arg-type]
        end = wanted + timedelta(minutes=self.clinic.slot_minutes)
        try:
            moved = self.store.reschedule_appointment(
                self.appointment_id, wanted, end)  # type: ignore[arg-type]
        except ConflictError:
            self._pending_slots = next_available(
                self.clinic, self.store, appt.doctor, start_from=wanted)
            self.state = "RESCHEDULE_TIME"
            return self._say(
                f"I am sorry, {appt.doctor} is not free at "
                f"{format_slot(wanted)}. The next free times are: " +
                "; ".join(format_slot(s) for s in self._pending_slots[:3]) +
                ". Please pick one.")
        self.state = "DONE"
        self.outcome = "rescheduled"
        return self._say(f"Done! Your appointment with {moved.doctor} has "
                         f"been moved to {format_slot(moved.start)}. "
                         "We will send a reminder before your visit.")

    # -- helpers --------------------------------------------------------
    def _say(self, message: str) -> str:
        self.transcript.append(
            {"speaker": "receptionist", "text": redact_pii(message)})
        return message
