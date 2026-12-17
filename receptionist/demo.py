"""Terminal demo: complete patient calls, end to end, no phone needed.

Usage:
    python -m receptionist.demo              # interactive: you play the patient
    python -m receptionist.demo --scripted   # book -> reschedule -> cancel,
                                              # three calls in one run
    python -m receptionist.demo --scenario faq
                                              # FAQ-only call, no booking
    python -m receptionist.demo --seed       # pre-fill a few bookings first

The receptionist prints with a [Receptionist] tag and the patient with
[Patient]. In the interactive mode, type your replies at the prompt;
type 'quit' to hang up.
"""

from __future__ import annotations

import argparse
import logging
from datetime import timedelta

from .adapters import build_llm
from .compliance_intl import compliance_readiness
from .config import ClinicConfig, Doctor, Settings, default_config_path
from .conversation import Receptionist
from .growth import build_owner_digest, calculate_roi, demo_scenarios
from .locales import get_locale
from .log import setup_logging
from .store_factory import build_store
from .timeutil import now_in

logger = logging.getLogger(__name__)


def build_scripted_calls(tz_name: str) -> dict[str, list[str]]:
    """The canned calls. The reschedule target is computed so it is
    always a future working day at 4pm."""
    now = now_in(tz_name) + timedelta(days=2)
    while now.weekday() == 6:  # Sunday — clinic closed
        now += timedelta(days=1)
    new_time = now.replace(hour=16, minute=0, second=0,
                           microsecond=0).strftime("%Y-%m-%d %H:%M")
    return {
        "booking": [
            "Hi, I would like to book an appointment.",
            "Riya Sharma",
            "9876543210",
            "Fever and cough for two days",
            "tomorrow at 10:30",
            "yes",
        ],
        "reschedule": [
            "Hi, please reschedule my appointment.",
            "9876543210",
            new_time,
        ],
        "cancel": [
            "Hi, I need to cancel my appointment.",
            "9876543210",
        ],
        "faq": [
            "What time do you close?",
            "Where are you located?",
            "How much does a consultation cost?",
        ],
    }


def run_scripted(receptionist: Receptionist, lines: list[str]) -> None:
    """One canned call: print each turn and the outcome."""
    print(receptionist.start())
    for line in lines:
        print(f"\n[Patient] {line}")
        reply = receptionist.handle(line)
        print(f"[Receptionist] {reply}")
        if receptionist.state == "DONE":
            break
    print(f"\nCall outcome: {receptionist.finish()}")


def run_all_scripted(store, clinic, llm) -> None:
    """Book, then reschedule, then cancel — one run showing the whole
    product. Each scenario is a separate call on the same store, so
    the reschedule and the cancellation act on the booking just made."""
    calls = build_scripted_calls(clinic.timezone)
    for name in ("booking", "reschedule", "cancel"):
        print(f"\n=== Scenario: {name} ===")
        run_scripted(Receptionist(clinic, store, llm), calls[name])


def run_growth_demo(store, clinic, llm) -> None:
    """Sales proof demo: ROI math, safety guardrails, owner digest.

    This is the two-minute owner demo in terminal form. It uses the
    clinic's own assumptions for ROI and never claims live telephony,
    payment or WhatsApp proof that has not happened yet.
    """
    roi = calculate_roi(
        missed_calls_per_day=6, booking_conversion_rate=0.35,
        average_value_inr=1200, working_days_per_month=26,
        monthly_fee_inr=5000, setup_fee_inr=15000)
    print("\n=== Missed-call ROI ===")
    print(roi["explanation"])
    print(f"Recovered bookings/month: "
          f"{roi['recovered_bookings_per_month']}")
    print(f"Recovered revenue/month: Rs. {roi['recovered_revenue_inr']:,.0f}")
    print(f"Net gain after monthly fee: Rs. {roi['net_gain_inr']:,.0f}")
    print(f"Break-even: {roi['break_even_bookings_per_month']} bookings/month; "
          f"payback: {roi['payback_days']} days")

    print("\n=== Safety guardrails ===")
    for label, line in (
        ("Emergency escalation", "My father has chest pain and cannot breathe."),
        ("Medical-advice boundary", "Which antibiotic should I take?"),
        ("Human handoff", "Please connect me to a human."),
    ):
        receptionist = Receptionist(clinic, store, llm)
        receptionist.start()
        reply = receptionist.handle(line)
        print(f"\n{label}: {line}")
        print(f"[Receptionist] {reply}")
        print(f"Outcome: {receptionist.finish()}")

    digest = build_owner_digest(
        store.list_appointments(), store.list_call_logs(), clinic=clinic)
    print("\n=== Owner digest ===")
    print(f"Bookings today: {digest['bookings_today']}; "
          f"calls today: {digest['calls_today']}; "
          f"after-hours saves: {digest['after_hours_saves']}")
    print("Top actions:")
    for action in digest["top_actions"]:
        print(f"- {action}")

    print("\n=== Demo scenarios ===")
    for scenario in demo_scenarios():
        print(f"- {scenario['title']}: {scenario['expected_outcome']}")

    print("\n=== 14-day pilot ===")
    print("Pass bar: at least 5 after-hours calls answered, at least "
          "3 real bookings, zero double-bookings, and the clinic "
          "confirms front-desk time saved. Demo first; no live-number "
          "promise until the clinic's Plivo application is approved "
          "and one real call passes.")


def foreign_demo_clinic(country: str) -> ClinicConfig:
    """Fictional foreign practice for demo only — no real PHI."""
    locale = get_locale(country)
    names = {"US": ("Smile Haus Dental", "America/Chicago"),
             "UK": ("Manchester Dental Practice", "Europe/London"),
             "CA": ("Downtown Dental Associates", "America/Toronto"),
             "AU": ("Sydney Implant Institute", "Australia/Sydney"),
             "AE": ("Precision Dental Clinic", "Asia/Dubai")}
    name, tz = names.get(locale.country, ("Demo Dental Practice",
                                         locale.timezone_examples[0]))
    return ClinicConfig(
        name=name, phone=locale.phone_example, country=locale.country,
        address="Demo address", timezone=tz,
        hours="Monday to Friday, 8 AM to 5 PM. Closed weekends.",
        consultation_fee="Consultation fee confirmed by the practice",
        doctors=[Doctor(name="Dr. Jane Smith", specialty="Dentist")],
        services=["Implants", "Invisalign", "Checkups"],
        working_days=[0, 1, 2, 3, 4],
        work_start="08:00", work_end="17:00")


def run_foreign_demo(store, llm, country: str = "US") -> None:
    """Foreign-first sales demo: locale ROI, safety, compliance."""
    locale = get_locale(country)
    clinic = foreign_demo_clinic(country)
    roi = calculate_roi(country=locale.country)
    print(f"\n=== Foreign demo: {clinic.name} ({locale.country_name}) ===")
    print(f"Currency: {locale.currency} | Emergency: "
          f"{locale.emergency_number} | Regime: "
          f"{locale.compliance_regime}")
    print("\n=== Missed-call ROI (illustrative) ===")
    print(roi["explanation"])
    print(f"Recovered revenue/month: {locale.currency} "
          f"{roi['recovered_revenue']:,.0f} "
          f"({locale.currency_symbol}{roi['recovered_revenue']:,.0f})")
    print(f"Break-even: {roi['break_even_bookings_per_month']} "
          f"bookings/month; payback: {roi['payback_days']} days")
    pricing = locale.proposed_pricing
    print(f"Proposed pilot pricing (pending Ashish approval): "
          f"{locale.currency} {pricing['setup_fee']:,} setup + "
          f"{locale.currency} {pricing['first_month_fee']:,} first month")

    print("\n=== Safety + privacy guardrails ===")
    for label, line in (
        ("Emergency", "My father has chest pain and cannot breathe."),
        ("Medical advice", "Can you diagnose this and tell me what to take?"),
        ("Privacy", "Are you recording this? Delete my data."),
        ("Human handoff", "Please connect me to a human."),
    ):
        receptionist = Receptionist(clinic, store, llm)
        print(f"\n[{label}] Greeting: {receptionist.start()}")
        print(f"[Patient] {line}")
        print(f"[Receptionist] {receptionist.handle(line)}")
        print(f"Outcome: {receptionist.finish()}")

    readiness = compliance_readiness(locale.country)
    print("\n=== Compliance readiness (honest) ===")
    print(f"Demo ready: {readiness['demo_ready']} | "
          f"Live ready: {readiness['live_ready']}")
    print(readiness["disclaimer"])
    print("Blockers: " + "; ".join(readiness["blockers"]))

    print("\n=== Demo scenarios ===")
    for scenario in demo_scenarios(country=locale.country):
        print(f"- {scenario['title']}: {scenario['expected_outcome']}")


async def run_voice_scripted(store, clinic, llm) -> None:
    """Same three calls, but through the voice pipeline: each patient
    line is mock audio (UTF-8 bytes, the stub STT convention), the
    reply comes back as mock audio and is printed as text. Proves
    the Pipecat-era voice path end to end without a phone or keys."""
    from .adapters import StubStt, StubTts
    from .voice_pipeline import VoicePipeline

    calls = build_scripted_calls(clinic.timezone)
    for name in ("booking", "reschedule", "cancel"):
        print(f"\n=== Voice scenario: {name} ===")
        pipeline = VoicePipeline.for_call(
            clinic, store, llm, StubStt(), StubTts(),
            caller_phone="9876543210")
        greeting, _audio = pipeline.start()
        print(f"[Receptionist] {greeting}")
        for line in calls[name]:
            print(f"\n[Patient] {line}")
            reply_audio = await pipeline.handle_audio(line.encode("utf-8"))
            print(f"[Receptionist] {reply_audio.decode('utf-8')}")
            if pipeline.receptionist.state == "DONE":
                break
        print(f"\nCall outcome: {pipeline.finish()}")


def run_interactive(receptionist: Receptionist) -> None:
    print(receptionist.start())
    while receptionist.state != "DONE":
        try:
            line = input("\n[Patient] ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n[Call ended]")
            break
        if line.lower() in ("quit", "hang up", "bye"):
            print("[Call ended]")
            break
        print(f"[Receptionist] {receptionist.handle(line)}")
    print(f"\nCall outcome: {receptionist.finish()}")


def seed_demo_data(store, clinic_name: str) -> None:
    """A couple of existing bookings so conflicts can be demoed."""
    from .config import Settings as _S  # local import, keeps module light
    settings = _S.load(default_config_path())
    tomorrow = (now_in(settings.clinic.timezone) + timedelta(days=1)).replace(
        hour=11, minute=0, second=0, microsecond=0)
    try:
        store.create_appointment(
            "Arjun Mehta", "9000000001", settings.clinic.doctors[0].name,
            "Follow-up", tomorrow,
            tomorrow + timedelta(minutes=settings.clinic.slot_minutes))
        print(f"Seeded: {settings.clinic.doctors[0].name} busy "
              f"tomorrow at 11:00 — try booking that time to see the "
              "conflict handling.")
    except Exception as exc:  # noqa: BLE001 - already seeded is fine
        logger.debug("seed_skipped error=%s", exc)


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="Clinic AI receptionist demo")
    parser.add_argument("--scripted", action="store_true",
                        help="run the canned calls: book, reschedule, cancel")
    parser.add_argument("--voice", action="store_true",
                        help="run the canned calls through the voice "
                             "pipeline (mock audio, stub STT/TTS)")
    parser.add_argument("--scenario",
                        choices=["booking", "reschedule", "cancel", "faq"],
                        help="run one canned call instead of the full run")
    parser.add_argument("--seed", action="store_true",
                        help="pre-fill a booking so conflicts can be demoed")
    parser.add_argument("--growth", action="store_true",
                        help="print missed-call ROI, safety guardrails, "
                             "owner digest and the 14-day pilot proof")
    parser.add_argument("--foreign", action="store_true",
                        help="foreign-first demo: locale ROI, safety, "
                             "compliance readiness (fictional data)")
    parser.add_argument("--country", default="US",
                        help="country for --foreign demo: US UK CA AU AE")
    parser.add_argument("--config", default=None,
                        help="path to config.yaml")
    args = parser.parse_args()

    settings = Settings.load(args.config or default_config_path())
    # Postgres when DATABASE_URL is set, else the SQLite fallback —
    # the demo runs the same scripted calls against either backend.
    store = build_store(settings)
    if args.seed:
        seed_demo_data(store, settings.clinic.name)
    llm = build_llm(settings.llm.provider, settings.llm.ollama_base_url,
                    settings.llm.ollama_model, settings.llm.timeout_s)
    print(f"=== {settings.clinic.name} — AI Voice Receptionist demo ===")
    print(f"LLM provider: {settings.llm.provider} "
          f"(change llm.provider in config.yaml to use Ollama)")
    if args.foreign:
        run_foreign_demo(store, llm, country=args.country)
    elif args.growth:
        run_growth_demo(store, settings.clinic, llm)
    elif args.voice:
        import asyncio

        asyncio.run(run_voice_scripted(store, settings.clinic, llm))
    elif args.scenario:
        calls = build_scripted_calls(settings.clinic.timezone)
        print(f"\n=== Scenario: {args.scenario} ===")
        run_scripted(Receptionist(settings.clinic, store, llm),
                     calls[args.scenario])
    elif args.scripted:
        run_all_scripted(store, settings.clinic, llm)
    else:
        run_interactive(Receptionist(settings.clinic, store, llm))


if __name__ == "__main__":  # pragma: no cover - exercised by subprocess tests
    main()
