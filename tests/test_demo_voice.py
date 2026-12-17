"""Step 2: the demo's --voice path — the three scripted calls
(book -> reschedule -> cancel) through the voice pipeline with
mock audio, proving the Pipecat-era voice path end to end without
a phone or keys."""

from __future__ import annotations

import asyncio

from receptionist.adapters import StubLlm
from receptionist.demo import run_voice_scripted


def test_demo_voice_scripted_books_reschedules_cancels(
        clinic, store, capsys):
    asyncio.run(run_voice_scripted(store, clinic, StubLlm()))
    out = capsys.readouterr().out
    assert "Voice scenario: booking" in out
    assert "Voice scenario: reschedule" in out
    assert "Voice scenario: cancel" in out
    assert "Call outcome: booked" in out
    assert "Call outcome: rescheduled" in out
    assert "Call outcome: cancelled" in out
    # The three calls leave exactly one appointment, cancelled.
    appts = store.list_appointments()
    assert len(appts) == 1
    assert appts[0].status == "cancelled"
