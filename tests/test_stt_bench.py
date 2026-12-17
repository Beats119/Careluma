"""Step 2: STT bench harness tests — WER math, scoring over the 50
fixtures, provider gating (no keys -> NOT CONFIGURED), and the CLI
running end to end on the stub/fake adapters."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from stt_bench import (
    FakeNoisyStt,
    build_adapter,
    fixture_audio,
    score_provider,
    wer,
)
from stt_fixtures import FIXTURES

from receptionist.adapters import StubStt


def test_fixtures_cover_fifty_utterances():
    assert len(FIXTURES) == 50
    categories = {f["category"] for f in FIXTURES}
    assert categories >= {"booking", "name", "date_time", "doctor",
                          "symptom", "code_switch"}
    assert all(f["text"].strip() for f in FIXTURES)
    assert len({f["id"] for f in FIXTURES}) == 50


def test_wer_identical_is_zero():
    assert wer("book an appointment", "book an appointment") == 0.0


def test_wer_one_word_wrong():
    assert wer("book an appointment", "book a appointment") == pytest.approx(1 / 3)


def test_wer_empty_hypothesis_is_one():
    assert wer("hello world", "") == 1.0
    assert wer("", "") == 0.0


def test_wer_case_insensitive():
    assert wer("Riya Sharma", "riya sharma") == 0.0


def test_score_provider_stub_is_perfect_on_mock_audio():
    result = score_provider("stub", StubStt(), FIXTURES, audio_dir=None)
    assert result["mean_wer"] == 0.0
    assert result["worst_wer"] == 0.0
    assert result["n"] == 50
    assert result["median_latency_ms"] >= 0
    assert result["total_minutes"] > 0


def test_score_provider_noisy_has_positive_wer():
    result = score_provider("noisy", FakeNoisyStt(), FIXTURES, audio_dir=None)
    assert result["mean_wer"] > 0.0
    assert result["worst_wer"] > result["mean_wer"]


def test_fixture_audio_mock_is_text_bytes():
    audio, duration = fixture_audio(FIXTURES[0], None)
    assert audio == FIXTURES[0]["text"].encode("utf-8")
    assert duration > 0


def test_build_adapter_returns_none_without_keys(monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)
    assert build_adapter("sarvam") is None
    assert build_adapter("deepgram") is None
    assert isinstance(build_adapter("stub"), StubStt)


def test_bench_cli_runs_and_prints_table(tmp_path):
    result = subprocess.run(
        [sys.executable, "scripts/stt_bench.py",
         "--providers", "stub,noisy,sarvam,deepgram"],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT),
         check=False)
    assert result.returncode == 0
    assert "stub" in result.stdout
    assert "noisy" in result.stdout
    assert "NOT CONFIGURED" in result.stdout
    assert "mock audio" in result.stdout.lower()
