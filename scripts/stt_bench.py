"""STT benchmark: Sarvam Saaras vs Deepgram Nova-3 (50-call gate).

The research report recommends Sarvam Saaras for Hinglish telephony
on the strength of a single benchmark (9.2% WER) — before committing
to it, the plan requires a 50-call Hindi/Hinglish test of Sarvam vs
Deepgram. This script IS that harness. It runs both STT adapters
over the 50 fixtures in scripts/stt_fixtures.py and scores WER +
latency + cost estimate, printing a comparison table.

Audio: with ``--audio-dir`` (a directory of ``<id>.wav`` files, one
per fixture — recorded on a phone or generated) the adapters get
real audio. Without it, the fixture text itself is sent as mock
audio (UTF-8 bytes): that only works for the stub / noisy fake
adapters, and the report says so. **A run on mock audio is a harness
self-test, not a provider verdict** — no Sarvam-vs-Deepgram verdict
exists until this script is run with real keys and real audio on
Khushi's laptop.

Providers: ``stub`` (perfect transcript — WER 0, proves the scorer),
``noisy`` (deterministic fake that drops words — proves WER > 0 is
detected), ``sarvam`` and ``deepgram`` (need SARVAM_API_KEY /
DEEPGRAM_API_KEY; without a key the provider is reported NOT
CONFIGURED and skipped, never faked).

Cost estimates (research report, list prices Nov 2026 — re-check
before budgeting): Sarvam Saaras Rs 0.49/min; Deepgram Nova-3
streaming $0.0077/min (Rs 0.73/min at Rs 95/$). Duration for mock
audio is estimated at 150 words/minute; for real WAV files it is
read from the file header.

Usage:
    python scripts/stt_bench.py                          # stub self-test
    python scripts/stt_bench.py --providers stub,noisy
    python scripts/stt_bench.py --providers sarvam,deepgram \\
        --audio-dir ~/stt-audio
    python scripts/stt_bench.py --providers sarvam,deepgram \\
        --audio-dir ~/stt-audio --verbose
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from receptionist.adapters import build_stt
from scripts.stt_fixtures import FIXTURES

# List prices from the research report (Nov 2026). Re-check live.
SARVAM_RS_PER_MIN = 0.49
DEEPGRAM_USD_PER_MIN = 0.0077
USD_TO_RS = 95.0
WORDS_PER_MINUTE = 150  # estimate for mock-audio duration


def wer(reference: str, hypothesis: str) -> float:
    """Word Error Rate: word-level Levenshtein distance / reference
    words. 0.0 is perfect; 1.0 means every word wrong (or the
    hypothesis is empty). Case-insensitive, punctuation ignored."""
    import re

    def _words(text: str) -> list[str]:
        return re.findall(r"[a-z0-9]+", text.lower())

    ref = _words(reference)
    hyp = _words(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    # Classic dynamic-programming edit distance over words.
    prev = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, start=1):
        cur = [i]
        for j, hyp_word in enumerate(hyp, start=1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ref_word != hyp_word)))
        prev = cur
    return prev[-1] / len(ref)


class FakeNoisyStt:
    """Deterministic test double: drops every 5th word of the mock
    audio. Proves the scorer detects errors (WER > 0) without any
    API key. Never a real provider — the name says so."""

    def transcribe(self, audio_bytes: bytes) -> str:
        words = audio_bytes.decode("utf-8", errors="ignore").split()
        kept = [w for i, w in enumerate(words) if (i + 1) % 5 != 0]
        return " ".join(kept)


def fixture_audio(fixture: dict, audio_dir: Path | None) -> tuple[bytes, float]:
    """(audio bytes, duration in minutes) for one fixture. Real WAV
    files when --audio-dir has <id>.wav; otherwise the fixture text
    as mock audio with an estimated duration."""
    if audio_dir is not None:
        path = audio_dir / f"{fixture['id']}.wav"
        if path.exists():
            with wave.open(str(path), "rb") as wav:
                frames = wav.getnframes()
                rate = wav.getframerate() or 8000
                minutes = frames / rate / 60
                return path.read_bytes(), minutes
    text = fixture["text"]
    words = len(text.split())
    return text.encode("utf-8"), words / WORDS_PER_MINUTE


def score_provider(name: str, adapter, fixtures: list[dict],
                   audio_dir: Path | None) -> dict:
    """Run one adapter over all fixtures. Returns the summary row
    (mean WER, median latency, total minutes, cost estimate)."""
    wers: list[float] = []
    latencies_ms: list[float] = []
    total_minutes = 0.0
    rows = []
    for fixture in fixtures:
        audio, minutes = fixture_audio(fixture, audio_dir)
        total_minutes += minutes
        started = time.monotonic()
        try:
            transcript = adapter.transcribe(audio)
            error = ""
        except Exception as exc:  # noqa: BLE001 - one bad fixture must not kill the run
            transcript, error = "", str(exc)
        elapsed_ms = (time.monotonic() - started) * 1000
        latencies_ms.append(elapsed_ms)
        score = wer(fixture["text"], transcript)
        wers.append(score)
        rows.append({"id": fixture["id"], "category": fixture["category"],
                     "expected": fixture["text"], "got": transcript,
                     "wer": round(score, 3),
                     "latency_ms": round(elapsed_ms, 1), "error": error})
    if name == "sarvam":
        cost_rs = total_minutes * SARVAM_RS_PER_MIN
    elif name == "deepgram":
        cost_rs = total_minutes * DEEPGRAM_USD_PER_MIN * USD_TO_RS
    else:
        cost_rs = 0.0
    return {
        "provider": name,
        "n": len(fixtures),
        "mean_wer": round(statistics.mean(wers), 4) if wers else 0.0,
        "worst_wer": round(max(wers), 4) if wers else 0.0,
        "median_latency_ms": round(statistics.median(latencies_ms), 1)
        if latencies_ms else 0.0,
        "total_minutes": round(total_minutes, 2),
        "cost_rs": round(cost_rs, 2),
        "cost_rs_per_100_calls": round(cost_rs / max(len(fixtures), 1) * 100, 2),
        "rows": rows,
    }


def build_adapter(name: str):
    """Adapter for a provider name, or None when it is not
    configured (no key) — the caller reports that, never fakes it."""
    import os

    if name == "stub":
        from receptionist.adapters import StubStt

        return StubStt()
    if name == "noisy":
        return FakeNoisyStt()
    if name == "sarvam":
        if not os.getenv("SARVAM_API_KEY"):
            return None
        return build_stt("sarvam", os.getenv("SARVAM_API_KEY"))
    if name == "deepgram":
        if not os.getenv("DEEPGRAM_API_KEY"):
            return None
        return build_stt("deepgram", os.getenv("DEEPGRAM_API_KEY"))
    raise ValueError(f"unknown provider {name!r} "
                     f"(use stub, noisy, sarvam or deepgram).")


def print_table(results: list[dict], skipped: list[str],
                audio_dir: Path | None) -> None:
    print(f"\nSTT benchmark — {len(FIXTURES)} fixtures "
          f"({'real audio from ' + str(audio_dir) if audio_dir else 'MOCK audio (fixture text as bytes)'})")
    print("=" * 100)
    header = (f"{'provider':<10} {'n':>3} {'mean WER':>9} {'worst WER':>10} "
              f"{'median ms':>10} {'minutes':>8} {'cost Rs':>8} "
              f"{'Rs/100 calls':>12}")
    print(header)
    print("-" * 100)
    for result in results:
        print(f"{result['provider']:<10} {result['n']:>3} "
              f"{result['mean_wer']:>9.4f} {result['worst_wer']:>10.4f} "
              f"{result['median_latency_ms']:>10.1f} "
              f"{result['total_minutes']:>8.2f} {result['cost_rs']:>8.2f} "
              f"{result['cost_rs_per_100_calls']:>12.2f}")
    for name in skipped:
        print(f"{name:<10} NOT CONFIGURED — set the API key to run it "
              f"(no verdict without a key).")
    print("=" * 100)
    if audio_dir is None:
        print("NOTE: mock audio — this run proves the harness works; it "
              "is NOT a Sarvam-vs-Deepgram verdict.")
    else:
        print("NOTE: real audio — compare mean WER across providers; "
              "the lower WER at acceptable latency wins.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--providers", default="stub",
                        help="comma list: stub,noisy,sarvam,deepgram")
    parser.add_argument("--audio-dir", default=None,
                        help="directory of <id>.wav files (real audio)")
    parser.add_argument("--verbose", action="store_true",
                        help="print per-fixture rows as JSON")
    parser.add_argument("--json", default=None,
                        help="write the full results JSON to this path")
    args = parser.parse_args()
    audio_dir = Path(args.audio_dir) if args.audio_dir else None
    if audio_dir is not None and not audio_dir.is_dir():
        print(f"error: --audio-dir {audio_dir} is not a directory.",
              file=sys.stderr)
        return 2
    results: list[dict] = []
    skipped: list[str] = []
    for name in [p.strip() for p in args.providers.split(",") if p.strip()]:
        adapter = build_adapter(name)
        if adapter is None:
            skipped.append(name)
            continue
        results.append(score_provider(name, adapter, FIXTURES, audio_dir))
    print_table(results, skipped, audio_dir)
    if args.verbose:
        for result in results:
            for row in result["rows"]:
                print(json.dumps(row, ensure_ascii=False))
    if args.json:
        Path(args.json).write_text(
            json.dumps({"results": results, "skipped": skipped},
                       indent=2, ensure_ascii=False))
        print(f"\nResults written to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
