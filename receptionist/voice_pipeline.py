"""Voice pipeline: Pipecat streaming + the deterministic state machine.

Layering (deliberate — see docs/decisions.md DV-16):
- The *brain* is still :class:`receptionist.conversation.Receptionist`
  (untouched). It decides every booking through the store; no LLM
  free-text ever becomes a booking.
- :class:`VoicePipeline` is the adapter-level driver: STT adapter ->
  Receptionist -> TTS adapter, with barge-in (``interrupt()`` drops
  an in-flight reply). It is what the demo and the headless tests use.
- The *live* path is a real Pipecat :class:`Pipeline`: STT service ->
  :class:`ReceptionistProcessor` (the same Receptionist, as Pipecat
  frames) -> TTS service, fed by Plivo media streams through
  Pipecat's ``PlivoFrameSerializer``. VAD and interruption handling
  are Pipecat's defaults (barge-in is on by default; an
  ``InterruptionFrame`` cancels in-flight TTS and clears the Plivo
  audio buffer via the serializer's ``clearAudio`` message).
- The LLM inside the Receptionist is the chain Gemini -> Ollama
  Qwen -> Stub (see :mod:`receptionist.adapters`). Pipecat's own LLM
  services are *not* used as the brain: the state machine already
  owns intent + booking, and a second LLM brain would be a second
  source of truth. The function-calling surface is the MCP server
  (:mod:`receptionist.mcp_server`), which exposes the same booking
  operations as tools.

Audio note: everything here is 8 kHz telephony audio on the Plivo
side (μ-law over the wire, PCM in the pipeline). The stub adapters
treat audio bytes as UTF-8 text — that is the mock-audio convention
for headless tests and the demo, never real audio.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from pipecat.frames.frames import (
    EndFrame,
    Frame,
    InputAudioRawFrame,
    InterruptionFrame,
    StartFrame,
    TextType,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.pipeline.worker import PipelineParams
from pipecat.processors.frame_processor import (
    FrameDirection,
    FrameProcessor,
)
from pipecat.serializers.plivo import PlivoFrameSerializer

from .adapters import StubStt, StubTts
from .conversation import Receptionist
from .log import mask_phone, mask_text

logger = logging.getLogger(__name__)

# Plivo media is 8 kHz; the pipeline runs at telephony rate.
PLIVO_SAMPLE_RATE = 8000


class VoicePipeline:
    """Adapter-level voice driver: STT -> Receptionist -> TTS.

    ``stt``/``tts`` are the plain adapters from
    :mod:`receptionist.adapters` (Sarvam/Deepgram/Kokoro or the
    stubs). ``receptionist`` is an already-created conversation —
    the Plivo stream path passes in the one created by /plivo/answer
    so the greeting turn is not repeated.
    """

    def __init__(self, receptionist: Receptionist, stt, tts):
        self.receptionist = receptionist
        self.stt = stt
        self.tts = tts
        self._interrupted = False

    @classmethod
    def for_call(cls, clinic, store, llm, stt, tts,
                 caller_phone: str = "") -> VoicePipeline:
        receptionist = Receptionist(clinic, store, llm,
                                    caller_phone=caller_phone)
        return cls(receptionist, stt, tts)

    # -- turns --------------------------------------------------------
    def start(self) -> tuple[str, bytes]:
        """Greeting text + its audio. The Receptionist's start() is
        what moves the state machine to ASK_INTENT."""
        import time as _time

        from .metrics import observe_tts_latency

        greeting = self.receptionist.start()
        _started = _time.perf_counter()
        audio = self.tts.speak(greeting)
        observe_tts_latency(_time.perf_counter() - _started)
        return greeting, audio

    async def handle_text(self, text: str) -> str:
        """One patient utterance (already transcribed) in, one reply
        out. An interruption that arrived since the last turn clears
        the flag — the new turn supersedes the dropped reply."""
        if self._interrupted:
            self._interrupted = False
        reply = self.receptionist.handle(text)
        logger.info("voice_turn caller=%s state=%s reply_len=%d",
                    mask_phone(self.receptionist.caller_phone),
                    self.receptionist.state, len(reply))
        return reply

    async def handle_audio(self, audio: bytes) -> bytes:
        """One audio chunk in, reply audio out. Empty audio or an
        empty transcript produces no reply (silence is not an error).
        A barge-in during this turn discards the reply audio — the
        booking, if already committed, still stands (it commits in
        the store before the reply is spoken)."""
        import time as _time

        from .metrics import observe_stt_latency, observe_tts_latency

        _started = _time.perf_counter()
        text = self.stt.transcribe(audio)
        observe_stt_latency(_time.perf_counter() - _started)
        if not text.strip():
            return b""
        logger.info("voice_transcript caller=%s text=%s",
                    mask_phone(self.receptionist.caller_phone),
                    mask_text(text))
        reply = self.receptionist.handle(text)
        if self._interrupted:
            self._interrupted = False
            logger.info("voice_reply_dropped_barge_in caller=%s",
                        mask_phone(self.receptionist.caller_phone))
            return b""
        _started = _time.perf_counter()
        audio_out = self.tts.speak(reply)
        observe_tts_latency(_time.perf_counter() - _started)
        return audio_out

    def interrupt(self) -> None:
        """Barge-in: the patient started speaking over the reply.
        The next turn (or the in-flight handle_audio) drops the
        reply audio. The conversation state is untouched — the
        patient is still mid-call, just talking over us."""
        self._interrupted = True
        logger.info("voice_interrupted caller=%s",
                    mask_phone(self.receptionist.caller_phone))

    def finish(self) -> str:
        """End the call: persist the transcript (via the
        Receptionist) and write a voice-channel audit row on
        Postgres. Returns the outcome."""
        outcome = self.receptionist.finish()
        audit_voice_call(self.receptionist.store,
                         self.receptionist.caller_phone, outcome)
        return outcome


def audit_voice_call(store, caller_phone: str, outcome: str) -> None:
    """One append-only audit row for a finished voice call
    (Postgres only; the SQLite fallback has no audit trail — DV-8).
    The actor is the channel ("voice"), never a phone number; the
    masked caller goes in details. Used by VoicePipeline.finish()
    and by the /plivo/hangup endpoint, which ends calls without a
    VoicePipeline."""
    if hasattr(store, "log_audit"):
        store.log_audit(
            actor="voice",
            action="voice_call_finished",
            entity_type="call",
            details={"outcome": outcome,
                     "caller": mask_phone(caller_phone)},
            clinic_id=getattr(store, "clinic_id", None))
        logger.info("voice_call_audited outcome=%s", outcome)


# -- Pipecat frame processors -------------------------------------------
# The live pipeline is STT -> ReceptionistProcessor -> TTS. The stub
# processors below are the headless stand-ins: audio bytes ARE utf-8
# text, so a test can drive a whole call with plain strings.

class StubSttProcessor(FrameProcessor):
    """Test STT: each InputAudioRawFrame's bytes decode as one
    utterance. Real audio would go through the Sarvam/Deepgram
    services built by :func:`build_pipecat_stt` instead."""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            text = frame.audio.decode("utf-8", errors="ignore").strip()
            if text:
                await self.push_frame(TranscriptionFrame(
                    text=text, user_id="", timestamp=time.time()))
            return
        await self.push_frame(frame, direction)


class ReceptionistProcessor(FrameProcessor):
    """The Pipecat "LLM" step: a final TranscriptionFrame becomes a
    Receptionist turn, and the reply becomes a TTSTextFrame. An
    InterruptionFrame marks a barge-in on the shared VoicePipeline
    and flows on downstream so the TTS service cancels its audio."""

    def __init__(self, voice_pipeline: VoicePipeline):
        super().__init__()
        self._pipeline = voice_pipeline

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InterruptionFrame):
            self._pipeline.interrupt()
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, TranscriptionFrame):
            if not frame.text.strip():
                return
            reply = await self._pipeline.handle_text(frame.text)
            if reply:
                await self.push_frame(TTSTextFrame(
                    text=reply, text_type=TextType.SENTENCE))
            return
        await self.push_frame(frame, direction)


class StubTtsProcessor(FrameProcessor):
    """Test TTS: a TTSTextFrame becomes one TTSAudioRawFrame per
    word, emitted one per ``chunk_delay_s`` so a barge-in can cancel
    the tail of a long reply. Audio bytes are the word itself (mock
    audio). A new TTSTextFrame cancels any reply still draining —
    that is barge-in at the TTS layer. ``chunks_emitted`` /
    ``chunks_total`` let tests assert a reply was truncated."""

    def __init__(self, chunk_delay_s: float = 0.05,
                 sample_rate: int = PLIVO_SAMPLE_RATE):
        super().__init__()
        self.chunk_delay_s = chunk_delay_s
        self.sample_rate = sample_rate
        self.chunks_total = 0
        self.chunks_emitted = 0
        self._drain_task: asyncio.Task | None = None

    async def _drain(self, words: list[str]) -> None:
        self.chunks_total = len(words)
        self.chunks_emitted = 0
        for word in words:
            await asyncio.sleep(self.chunk_delay_s)
            await self.push_frame(TTSAudioRawFrame(
                audio=word.encode("utf-8"),
                sample_rate=self.sample_rate, num_channels=1))
            self.chunks_emitted += 1

    def _cancel_drain(self) -> None:
        if self._drain_task is not None and not self._drain_task.done():
            self._drain_task.cancel()
        self._drain_task = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InterruptionFrame):
            self._cancel_drain()
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, TTSTextFrame):
            self._cancel_drain()
            words = frame.text.split()
            self._drain_task = asyncio.create_task(self._drain(words))
            return
        await self.push_frame(frame, direction)


class PlivoSinkProcessor(FrameProcessor):
    """Last step of a Plivo call pipeline: serialise output frames
    with the PlivoFrameSerializer and send them down the media
    websocket (``playAudio`` for reply audio, ``clearAudio`` for a
    barge-in). ``send`` is the websocket's send_text coroutine."""

    def __init__(self, serializer: PlivoFrameSerializer, send):
        super().__init__()
        self._serializer = serializer
        self._send = send

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, (TTSAudioRawFrame, InterruptionFrame)):
            payload = await self._serializer.serialize(frame)
            if payload is not None:
                await self._send(payload)
        # Every frame is pushed onward (even the serialised ones):
        # the pipeline worker only considers the pipeline started —
        # and finished — once StartFrame/EndFrame reach its own sink
        # past this processor. Swallowing them stalls the pipeline.
        await self.push_frame(frame, direction)


# -- Pipecat service factories -------------------------------------------
# Real services when configured, stub processors when not. Every
# branch logs what it actually chose, so /health and the logs say
# "stub" instead of silently pretending a provider is live.

def build_pipecat_stt(settings) -> tuple[Any, str]:
    """(service, provider_name). Sarvam/Deepgram need their API key;
    without one (or if the Pipecat service cannot be constructed)
    the stub processor is used and the choice is logged."""
    provider = settings.voice.stt_provider
    if provider == "sarvam":
        if not settings.voice.sarvam_api_key:
            logger.warning(
                "pipecat_stt_not_configured provider=sarvam "
                "(SARVAM_API_KEY unset)")
            return StubSttProcessor(), "stub"
        try:
            from pipecat.services.sarvam.stt import SarvamSTTService

            service = SarvamSTTService(
                api_key=settings.voice.sarvam_api_key,
                settings=SarvamSTTService.Settings(
                    model=settings.voice.sarvam_stt_model))
            return service, "sarvam"
        except Exception as exc:  # noqa: BLE001 - fall back to stub
            logger.warning("pipecat_stt_fallback provider=sarvam error=%s",
                           exc)
    elif provider == "deepgram":
        if not settings.voice.deepgram_api_key:
            logger.warning(
                "pipecat_stt_not_configured provider=deepgram "
                "(DEEPGRAM_API_KEY unset)")
            return StubSttProcessor(), "stub"
        try:
            from pipecat.services.deepgram.stt import DeepgramSTTService

            service = DeepgramSTTService(
                api_key=settings.voice.deepgram_api_key,
                settings=DeepgramSTTService.Settings(
                    model=settings.voice.deepgram_model))
            return service, "deepgram"
        except Exception as exc:  # noqa: BLE001 - fall back to stub
            logger.warning("pipecat_stt_fallback provider=deepgram error=%s",
                           exc)
    return StubSttProcessor(), "stub"


def build_pipecat_tts(settings) -> tuple[Any, str]:
    """(service, provider_name). Same fallback rule as STT. Kokoro
    is local (no key) — it is only skipped when kokoro-onnx cannot
    be imported or its model files cannot be fetched."""
    provider = settings.voice.tts_provider
    if provider == "sarvam":
        if not settings.voice.sarvam_api_key:
            logger.warning(
                "pipecat_tts_not_configured provider=sarvam "
                "(SARVAM_API_KEY unset)")
            return StubTtsProcessor(), "stub"
        try:
            from pipecat.services.sarvam.tts import SarvamTTSService

            service = SarvamTTSService(
                api_key=settings.voice.sarvam_api_key,
                settings=SarvamTTSService.Settings(
                    model=settings.voice.sarvam_tts_model))
            return service, "sarvam"
        except Exception as exc:  # noqa: BLE001 - fall back to stub
            logger.warning("pipecat_tts_fallback provider=sarvam error=%s",
                           exc)
    elif provider == "kokoro":
        try:
            from pipecat.services.kokoro.tts import KokoroTTSService

            service = KokoroTTSService(
                settings=KokoroTTSService.Settings(
                    voice=settings.voice.kokoro_voice))
            return service, "kokoro"
        except Exception as exc:  # noqa: BLE001 - fall back to stub
            logger.warning("pipecat_tts_fallback provider=kokoro error=%s",
                           exc)
    return StubTtsProcessor(), "stub"


def build_call_pipeline(settings, voice_pipeline: VoicePipeline,
                        serializer: PlivoFrameSerializer | None = None,
                        send=None) -> tuple[Pipeline, PipelineTask]:
    """The Pipecat pipeline for one call. With a serializer + send
    (the Plivo media path) a sink serialises replies back to Plivo;
    without them the pipeline is headless (tests/demo) and ends at
    the TTS processor — the caller collects frames from the task
    instead. VAD/interruption are Pipecat defaults (barge-in on)."""
    stt, stt_name = build_pipecat_stt(settings)
    tts, tts_name = build_pipecat_tts(settings)
    logger.info("call_pipeline_built stt=%s tts=%s", stt_name, tts_name)
    processors: list[FrameProcessor] = [
        stt,
        ReceptionistProcessor(voice_pipeline),
        tts,
    ]
    if serializer is not None and send is not None:
        processors.append(PlivoSinkProcessor(serializer, send))
    pipeline = Pipeline(processors)
    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=PLIVO_SAMPLE_RATE,
            audio_out_sample_rate=PLIVO_SAMPLE_RATE),
        cancel_on_idle_timeout=False)
    return pipeline, task


# -- Plivo media-stream session -------------------------------------------
# The /plivo/stream websocket handler hands the socket to this
# session. The serializer needs Plivo's streamId, which only arrives
# in the first ("start") message — so the session reads that message
# itself, then builds the pipeline. That is why the session drives
# the websocket loop directly instead of using Pipecat's
# FastAPIWebsocketTransport (which wants the serializer up-front).

class PlivoMediaSession:
    """One Plivo media-stream call. Reads Plivo JSON messages
    (``start``/``media``/``stop``), feeds audio frames into the
    Pipecat pipeline, and sends the serialised replies back. The
    Receptionist comes from /plivo/answer (keyed by CallUUID, so
    the greeting is not repeated); an unknown callId closes the
    socket with 4403."""

    def __init__(self, websocket, settings, calls: dict,
                 stt=None, tts=None):
        self._websocket = websocket
        self._settings = settings
        self._calls = calls
        self._stt_override = stt
        self._tts_override = tts
        self._voice_pipeline: VoicePipeline | None = None

    async def run(self) -> str:
        """Run the session to the end of the call. Returns the
        outcome ("" when the call was never identified)."""
        websocket = self._websocket
        await websocket.accept()
        stream_id = ""
        call_id = ""
        serializer: PlivoFrameSerializer | None = None
        task: PipelineTask | None = None
        # handle_sigint=False: the runner's SIGINT handler needs the
        # main thread's event loop (loop.add_signal_handler raises in
        # a worker thread — e.g. under uvicorn/TestClient portals).
        # The HTTP server owns process signals; the runner must not.
        runner = PipelineRunner(handle_sigint=False)
        started = asyncio.Event()
        reader_done = asyncio.Event()
        worker_added = asyncio.Event()

        async def _reader() -> None:
            nonlocal stream_id, call_id, serializer, task
            try:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        break
                    raw = message.get("text") or message.get("bytes")
                    if raw is None:
                        continue
                    try:
                        event = json.loads(raw)
                    except (json.JSONDecodeError, TypeError):
                        continue
                    kind = event.get("event")
                    if kind == "start":
                        start = event.get("start", {})
                        stream_id = str(start.get("streamId", ""))
                        call_id = str(start.get("callId", ""))
                        entry = self._calls.get(call_id)
                        if entry is None:
                            logger.warning(
                                "plivo_stream_unknown_call call_id=%s",
                                call_id)
                            await websocket.close(code=4403)
                            return
                        params = PlivoFrameSerializer.InputParams(
                            auto_hang_up=False)
                        serializer = PlivoFrameSerializer(
                            stream_id, call_id=call_id or None,
                            params=params)
                        # The Pipecat STT/TTS services do the actual
                        # speech work in this path (see
                        # build_call_pipeline); the VoicePipeline's
                        # plain adapters are only its text-turn
                        # driver, so stubs are correct here unless a
                        # test overrides them.
                        stt = self._stt_override or StubStt()
                        tts = self._tts_override or StubTts()
                        self._voice_pipeline = VoicePipeline(
                            entry["receptionist"], stt, tts)
                        _pipeline, task = build_call_pipeline(
                            self._settings, self._voice_pipeline,
                            serializer=serializer,
                            send=websocket.send_text)
                        # The serializer is not a pipeline processor
                        # in Pipecat 1.16 — it is set up by the
                        # transport. This session is the transport, so
                        # it sets the serializer up itself. The
                        # serializer's setup only reads the sample
                        # rates, but the setup object requires a
                        # clock, a task manager and the pipeline
                        # worker — so it gets a real SystemClock, a
                        # real TaskManager, and the task itself (a
                        # PipelineTask IS the PipelineWorker).
                        from pipecat.clocks.system_clock import SystemClock
                        from pipecat.processors.frame_processor import (
                            FrameProcessorSetup,
                        )
                        from pipecat.utils.asyncio.task_manager import (
                            TaskManager,
                        )

                        await serializer.setup(FrameProcessorSetup(
                            clock=SystemClock(),
                            task_manager=TaskManager(),
                            pipeline_worker=task,
                            audio_in_sample_rate=PLIVO_SAMPLE_RATE,
                            audio_out_sample_rate=PLIVO_SAMPLE_RATE))

                        @task.event_handler("on_pipeline_started")
                        async def _on_started(_task, _frame):
                            started.set()

                        await runner.add_workers(task)
                        worker_added.set()
                    elif kind == "media" and task is not None:
                        frame = await serializer.deserialize(raw)
                        if frame is not None:
                            await asyncio.wait_for(
                                started.wait(), timeout=10)
                            await task.queue_frame(frame)
                    elif kind == "stop":
                        if task is not None:
                            await task.queue_frame(EndFrame())
                        break
            except Exception as exc:  # noqa: BLE001 - end the call cleanly
                logger.warning("plivo_stream_reader_error error=%s", exc)
            finally:
                reader_done.set()
                if task is not None and not task.has_finished:
                    try:
                        await task.queue_frame(EndFrame())
                    except Exception as exc:  # noqa: BLE001 - task may be gone
                        logger.debug("plivo_stream_end_failed error=%s", exc)

        async def _run_task() -> None:
            # Wait until the worker exists (start event) or the reader
            # is done (no start event — nothing to run).
            while task is None and not reader_done.is_set():
                await asyncio.sleep(0.01)
            if task is None:
                return
            await worker_added.wait()
            await runner.run()

        results = await asyncio.gather(_reader(), _run_task(),
                                       return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                # _run_task failing must not vanish: the reader would
                # otherwise sit in started.wait() until its timeout.
                logger.warning("plivo_stream_worker_error error=%s", result)
        if task is not None and not task.has_finished:
            try:
                await task.cancel()
            except Exception as exc:  # noqa: BLE001 - already finished
                logger.debug("plivo_stream_cancel_failed error=%s", exc)
        outcome = ""
        if self._voice_pipeline is not None:
            outcome = self._voice_pipeline.finish()
        self._calls.pop(call_id, None)
        logger.info("plivo_stream_finished call_id=%s outcome=%s",
                    call_id, outcome)
        return outcome


# -- headless test helper ---------------------------------------------------

async def run_headless_pipeline(processors: list[FrameProcessor],
                                frames: list[Frame],
                                timeout_s: float = 5.0,
                                done_when=None) -> list[Frame]:
    """Run a Pipecat pipeline headless (tests): feed ``frames`` in,
    collect everything that reaches the end. Returns the collected
    output frames (StartFrame excluded). ``done_when`` is an optional
    predicate over the collected frames: the driver waits until it
    is true (or the timeout) before ending the pipeline — needed
    because the stub TTS drains its reply over several event-loop
    ticks, after the last input frame was queued."""
    collected: list[Frame] = []

    class _Sink(FrameProcessor):
        async def process_frame(self, frame: Frame,
                                direction: FrameDirection):
            await super().process_frame(frame, direction)
            if not isinstance(frame, StartFrame):
                collected.append(frame)
            # Push onward: the worker needs StartFrame/EndFrame to
            # reach its own sink to mark the pipeline started/finished.
            await self.push_frame(frame, direction)

    pipeline = Pipeline([*processors, _Sink()])
    task = PipelineTask(pipeline, cancel_on_idle_timeout=False)
    # handle_sigint=False: the runner's SIGINT handler needs the main
    # thread's loop; the test/host process owns signals, not the runner.
    runner = PipelineRunner(handle_sigint=False)
    started = asyncio.Event()

    @task.event_handler("on_pipeline_started")
    async def _on_started(_task, _frame):
        started.set()

    async def _drive() -> None:
        await runner.add_workers(task)

        async def _push() -> None:
            await asyncio.wait_for(started.wait(), timeout=timeout_s)
            for frame in frames:
                await task.queue_frame(frame)
            if done_when is not None:
                deadline = time.monotonic() + timeout_s
                while not done_when(collected):
                    if time.monotonic() > deadline:
                        break
                    await asyncio.sleep(0.02)
            else:
                await asyncio.sleep(0.2)
            await task.queue_frame(EndFrame())

        await asyncio.gather(runner.run(), _push())

    await asyncio.wait_for(_drive(), timeout=timeout_s + 10)
    return collected
