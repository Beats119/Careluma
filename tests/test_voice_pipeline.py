"""Step 2: voice pipeline tests — Pipecat + adapters, headless.

All audio here is MOCK audio (the stub convention: audio bytes ARE
UTF-8 text). No microphone, speaker, API key or phone call is needed.
Real audio latency and real provider behaviour are still untested
live — see docs/decisions.md DV-16+.
"""

from __future__ import annotations

import asyncio

import pytest
from pipecat.frames.frames import (
    InputAudioRawFrame,
    InterruptionFrame,
    TextType,
    TTSAudioRawFrame,
    TTSTextFrame,
)

from receptionist.adapters import StubLlm, StubStt, StubTts
from receptionist.voice_pipeline import (
    ReceptionistProcessor,
    StubSttProcessor,
    StubTtsProcessor,
    VoicePipeline,
    build_call_pipeline,
    build_pipecat_stt,
    build_pipecat_tts,
    run_headless_pipeline,
)
from tests.conftest import next_working_day


def _pipeline(clinic, store, phone="9876543210") -> VoicePipeline:
    return VoicePipeline.for_call(clinic, store, StubLlm(), StubStt(),
                                  StubTts(), caller_phone=phone)


def _audio(text: str) -> bytes:
    return text.encode("utf-8")


# -- adapter-level VoicePipeline -------------------------------------------

def test_voice_pipeline_books_via_audio(clinic, store):
    pipeline = _pipeline(clinic, store)
    greeting, audio = pipeline.start()
    assert "Sunrise" in greeting or "Test Clinic" in greeting
    assert audio == greeting.encode("utf-8")  # stub TTS: text IS audio
    asyncio.run(pipeline.handle_audio(
        _audio("I would like to book an appointment")))
    asyncio.run(pipeline.handle_audio(_audio("Riya Sharma")))
    asyncio.run(pipeline.handle_audio(_audio("9876543210")))
    asyncio.run(pipeline.handle_audio(_audio("Fever and cough")))
    asyncio.run(pipeline.handle_audio(_audio("tomorrow at 10:30")))
    reply = asyncio.run(pipeline.handle_audio(_audio("yes")))
    assert "confirmed" in reply.decode("utf-8")
    assert pipeline.finish() == "booked"
    assert len(store.list_appointments()) == 1


def test_voice_pipeline_reschedule_then_cancel(clinic, store):
    calls = [
        ["I would like to book an appointment", "Riya Sharma",
         "9876543210", "Fever", "tomorrow at 10:30", "yes"],
        ["Hi, please reschedule my appointment", "9876543210",
         next_working_day(2).strftime("%Y-%m-%d 16:00")],
        ["Hi, I need to cancel my appointment", "9876543210"],
    ]
    outcomes = []
    for lines in calls:
        pipeline = _pipeline(clinic, store)
        pipeline.start()
        for line in lines:
            asyncio.run(pipeline.handle_audio(_audio(line)))
        outcomes.append(pipeline.finish())
    assert outcomes == ["booked", "rescheduled", "cancelled"]
    assert store.list_appointments(status="booked") == []
    assert len(store.list_appointments(status="cancelled")) == 1


def test_voice_pipeline_empty_audio_is_silence(clinic, store):
    pipeline = _pipeline(clinic, store)
    pipeline.start()
    assert asyncio.run(pipeline.handle_audio(b"")) == b""
    assert asyncio.run(pipeline.handle_audio(b"   ")) == b""
    assert pipeline.receptionist.state == "ASK_INTENT"


def test_voice_pipeline_barge_in_drops_reply(clinic, store):
    """Interrupt between turns: the reply to the next turn is
    discarded, not played over the patient — then normal service
    resumes on the turn after."""
    pipeline = _pipeline(clinic, store)
    pipeline.start()
    # Interrupt *before* the turn's TTS is produced: the flag must
    # still drop the reply.
    asyncio.run(pipeline.handle_audio(
        _audio("I would like to book an appointment")))
    pipeline.interrupt()
    reply = asyncio.run(pipeline.handle_audio(_audio("Riya Sharma")))
    assert reply == b""
    # The dropped turn still advanced the conversation (the name was
    # collected before the reply was dropped; the caller phone was
    # already known, so the phone step is skipped) — the next turn
    # asks for a time, and normal service resumes.
    reply = asyncio.run(pipeline.handle_audio(_audio("9876543210")))
    assert b"When would you like" in reply


def test_voice_pipeline_interrupt_flag_clears_on_next_turn(clinic, store):
    pipeline = _pipeline(clinic, store)
    pipeline.start()
    pipeline.interrupt()
    reply = asyncio.run(pipeline.handle_audio(
        _audio("I would like to book an appointment")))
    assert reply == b""  # dropped by the barge-in
    reply = asyncio.run(pipeline.handle_audio(_audio("Riya Sharma")))
    assert reply != b""  # flag cleared, normal service resumes


# -- Pipecat frame pipeline (headless) --------------------------------------

def _audio_frame(text: str) -> InputAudioRawFrame:
    return InputAudioRawFrame(audio=_audio(text), sample_rate=8000,
                              num_channels=1)


def _words(out) -> str:
    chunks = [f.audio for f in out if isinstance(f, TTSAudioRawFrame)]
    return b" ".join(chunks).decode("utf-8")


def test_pipecat_pipeline_books_end_to_end(clinic, store):
    pipeline = _pipeline(clinic, store)
    pipeline.start()
    turns = ["I would like to book an appointment", "Riya Sharma",
             "9876543210", "Fever and cough", "tomorrow at 10:30", "yes"]
    for turn in turns:
        # Fresh processors per turn: a FrameProcessor belongs to one
        # pipeline run and cannot be reused across runs.
        processors = [StubSttProcessor(),
                      ReceptionistProcessor(pipeline),
                      StubTtsProcessor(chunk_delay_s=0.005)]
        out = asyncio.run(run_headless_pipeline(
            processors, [_audio_frame(turn)],
            done_when=lambda c: any(
                isinstance(f, TTSAudioRawFrame) for f in c)))
        assert _words(out), f"no reply audio for {turn!r}"
    assert pipeline.receptionist.state == "DONE"
    assert pipeline.finish() == "booked"
    assert len(store.list_appointments()) == 1


def test_pipecat_pipeline_interruption_truncates_reply(clinic, store):
    """Barge-in mid-reply: an InterruptionFrame cancels the TTS
    drain, so the patient hears only the first words, not the whole
    confirmation. The booking itself is untouched (it commits in
    the store before the reply is spoken)."""
    pipeline = _pipeline(clinic, store)
    pipeline.start()
    tts = StubTtsProcessor(chunk_delay_s=0.05)
    processors = [StubSttProcessor(), ReceptionistProcessor(pipeline), tts]

    async def _run() -> None:
        # Drive the pipeline manually so the interruption lands
        # between chunks: book first, then interrupt the long reply.
        from pipecat.frames.frames import EndFrame
        from pipecat.pipeline.pipeline import Pipeline
        from pipecat.pipeline.runner import PipelineRunner
        from pipecat.pipeline.task import PipelineTask
        from pipecat.processors.frame_processor import FrameProcessor

        collected: list = []

        class Sink(FrameProcessor):
            async def process_frame(self, frame, direction):
                await super().process_frame(frame, direction)
                collected.append(frame)
                await self.push_frame(frame, direction)

        task = PipelineTask(
            Pipeline([*processors, Sink()]), cancel_on_idle_timeout=False)
        runner = PipelineRunner(handle_sigint=False)
        await runner.add_workers(task)
        started = asyncio.Event()

        @task.event_handler("on_pipeline_started")
        async def _on_started(_task, _frame):
            started.set()

        async def _push():
            await asyncio.wait_for(started.wait(), timeout=5)
            await task.queue_frame(
                _audio_frame("I would like to book an appointment"))
            await asyncio.sleep(0.6)  # let the reply start draining
            await task.queue_frame(InterruptionFrame())
            await asyncio.sleep(0.6)  # let the rest (not) drain
            await task.queue_frame(EndFrame())

        await asyncio.gather(runner.run(), _push())
        assert tts.chunks_total > 0
        assert tts.chunks_emitted < tts.chunks_total, (
            f"interruption did not truncate: "
            f"{tts.chunks_emitted}/{tts.chunks_total} chunks emitted")
        assert tts.chunks_emitted >= 1

    asyncio.run(_run())


def test_receptionist_processor_passes_interruption_through(clinic, store):
    pipeline = _pipeline(clinic, store)
    pipeline.start()
    processors = [ReceptionistProcessor(pipeline)]
    out = asyncio.run(run_headless_pipeline(
        processors, [InterruptionFrame()]))
    assert any(isinstance(f, InterruptionFrame) for f in out)


def test_stub_tts_processor_splits_reply_into_chunks(clinic, store):
    tts = StubTtsProcessor(chunk_delay_s=0.001)
    out = asyncio.run(run_headless_pipeline(
        [tts], [TTSTextFrame(text="one two three",
                             text_type=TextType.SENTENCE)],
        done_when=lambda c: sum(
            1 for f in c if isinstance(f, TTSAudioRawFrame)) >= 3))
    assert _words(out) == "one two three"
    assert tts.chunks_total == 3
    assert tts.chunks_emitted == 3


# -- Pipecat service factories ----------------------------------------------

def test_pipecat_factories_use_stub_without_keys():
    from receptionist.config import Settings

    settings = Settings()
    stt, stt_name = build_pipecat_stt(settings)
    tts, tts_name = build_pipecat_tts(settings)
    assert stt_name == "stub"
    assert tts_name == "stub"
    assert isinstance(stt, StubSttProcessor)
    assert isinstance(tts, StubTtsProcessor)


def test_voice_pipeline_audit_row_on_postgres():
    """VoicePipeline.finish() writes a voice_call_finished audit row
    (actor "voice", masked caller) on Postgres."""
    from receptionist.config import Settings
    from receptionist.pgstore import PostgresStore
    from tests.conftest import (
        pg_drop_db,
        pg_fresh_db,
        pg_server_available,
    )

    if not pg_server_available():
        pytest.skip("no Postgres server at TEST_DATABASE_URL")
    url = pg_fresh_db("test_step2_voice_audit")
    try:
        settings = Settings()
        store = PostgresStore(url)
        store.ensure_schema()
        clinic = store.seed_default_clinic(settings)
        pipeline = VoicePipeline.for_call(
            settings.clinic, store, StubLlm(), StubStt(), StubTts(),
            caller_phone="9876543210")
        pipeline.start()
        asyncio.run(pipeline.handle_audio(
            b"I would like to book an appointment"))
        assert pipeline.finish() == ""
        rows = store.list_audit(clinic_id=clinic.id)
        voice_rows = [r for r in rows
                      if r["action"] == "voice_call_finished"]
        assert len(voice_rows) == 1
        assert voice_rows[0]["actor"] == "voice"
        assert voice_rows[0]["details"]["caller"] == "******3210"
        store.close()
    finally:
        pg_drop_db("test_step2_voice_audit")


def test_pipecat_factories_fall_back_when_key_missing(monkeypatch):
    from receptionist.config import Settings

    settings = Settings()
    settings.voice.stt_provider = "sarvam"
    settings.voice.tts_provider = "sarvam"
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    _, stt_name = build_pipecat_stt(settings)
    _, tts_name = build_pipecat_tts(settings)
    assert stt_name == "stub"
    assert tts_name == "stub"


def test_pipecat_factories_construct_real_services_with_keys(monkeypatch):
    """With (fake) keys, the factories build the real Pipecat
    services — construction only, no network calls, no live API.
    The sandbox proxy env vars are unset for this test: the sarvamai
    SDK's httpx client fails to construct while they are set (DV-2x);
    on the VPS they are not set."""
    from receptionist.config import Settings

    for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
                "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY"):
        monkeypatch.delenv(var, raising=False)
    settings = Settings()
    settings.voice.stt_provider = "sarvam"
    settings.voice.sarvam_api_key = "fake-key"
    settings.voice.tts_provider = "kokoro"
    _, stt_name = build_pipecat_stt(settings)
    assert stt_name == "sarvam"
    _, tts_name = build_pipecat_tts(settings)
    assert tts_name == "kokoro"
    settings.voice.stt_provider = "deepgram"
    settings.voice.deepgram_api_key = "fake-key"
    _, stt_name = build_pipecat_stt(settings)
    assert stt_name == "deepgram"


def test_build_call_pipeline_headless(clinic, store):
    from receptionist.config import Settings

    pipeline = _pipeline(clinic, store)
    _, task = build_call_pipeline(Settings(), pipeline)
    assert task is not None
