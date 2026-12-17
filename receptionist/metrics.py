"""Prometheus metrics (Step 5, open-source ``prometheus_client``).

One module-level registry (the default REGISTRY): counters and
histograms are process-wide, which is what Prometheus scrapes.
Nothing here holds patient data — labels are method, route template,
status, provider, channel and outcome only; no phone numbers, no
patient names, no clinic names.

Counters (all ``_total``):
- ``http_requests_total{method, route, status}`` + the
  ``http_request_duration_seconds`` histogram — every HTTP request.
- ``bookings_created_total`` / ``bookings_cancelled_total`` /
  ``bookings_rescheduled_total`` / ``booking_conflicts_total``.
- ``call_outcomes_total{outcome}`` — finished voice calls.
- ``webhook_total{provider, status}`` — plivo / razorpay / whatsapp
  webhook deliveries, ``success`` or ``failure``.
- ``reminder_sends_total{channel}`` — whatsapp / sms / failed /
  blocked / deferred.
- ``db_pool_connections`` gauge — SQLAlchemy pool state when the
  store has an engine (Postgres); 0/unknown on SQLite.

Histograms: ``stt_latency_seconds``, ``tts_latency_seconds``,
``llm_latency_seconds`` — observed in the voice pipeline (stub
timings in tests; real provider timings on live calls) and in the
LLM chain. ``observe_*`` helpers are no-ops-safe: they never raise,
so a metrics failure can never break a patient call.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

logger = logging.getLogger(__name__)

HTTP_REQUESTS = Counter(
    "http_requests_total", "HTTP requests by method, route and status",
    ["method", "route", "status"])
HTTP_DURATION = Histogram(
    "http_request_duration_seconds", "HTTP request latency in seconds",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0))
BOOKINGS_CREATED = Counter(
    "bookings_created_total", "Appointments created via any channel")
BOOKINGS_CANCELLED = Counter(
    "bookings_cancelled_total", "Appointments cancelled via any channel")
BOOKINGS_RESCHEDULED = Counter(
    "bookings_rescheduled_total", "Appointments rescheduled via any channel")
BOOKING_CONFLICTS = Counter(
    "booking_conflicts_total",
    "Booking attempts refused as double-bookings (409)")
CALL_OUTCOMES = Counter(
    "call_outcomes_total", "Finished voice calls by outcome", ["outcome"])
WEBHOOKS = Counter(
    "webhook_total", "Webhook deliveries by provider and result",
    ["provider", "status"])
REMINDER_SENDS = Counter(
    "reminder_sends_total", "Reminder attempts by channel/result",
    ["channel"])
STT_LATENCY = Histogram(
    "stt_latency_seconds", "Speech-to-text latency in seconds",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0))
TTS_LATENCY = Histogram(
    "tts_latency_seconds", "Text-to-speech latency in seconds",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0))
LLM_LATENCY = Histogram(
    "llm_latency_seconds", "LLM intent-classification latency in seconds",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0))
DB_POOL = Gauge(
    "db_pool_connections", "SQLAlchemy pool connections by state",
    ["state"])


def observe_http(method: str, route: str, status: int,
                 duration_s: float) -> None:
    """Record one HTTP request (called by the app middleware)."""
    try:
        HTTP_REQUESTS.labels(method=method, route=route,
                             status=str(status)).inc()
        HTTP_DURATION.labels(method=method, route=route).observe(duration_s)
    except Exception:  # metrics must never break a request
        logger.debug("metrics_observe_http_failed", exc_info=True)


def observe_stt_latency(seconds: float) -> None:
    try:
        STT_LATENCY.observe(max(0.0, seconds))
    except Exception:  # metrics must never break a call
        logger.debug("metrics_observe_stt_failed", exc_info=True)


def observe_tts_latency(seconds: float) -> None:
    try:
        TTS_LATENCY.observe(max(0.0, seconds))
    except Exception:  # metrics must never break a call
        logger.debug("metrics_observe_tts_failed", exc_info=True)


def observe_llm_latency(seconds: float) -> None:
    try:
        LLM_LATENCY.observe(max(0.0, seconds))
    except Exception:  # metrics must never break a call
        logger.debug("metrics_observe_llm_failed", exc_info=True)


@contextmanager
def timed_llm():
    """Time one LLM call and record it, e.g.::

        with timed_llm():
            intent = llm.classify_intent(text)
    """
    start = time.perf_counter()
    try:
        yield
    finally:
        observe_llm_latency(time.perf_counter() - start)


def update_db_pool_metrics(store) -> None:
    """Refresh the pool gauge from a store's engine, when it has one
    (Postgres). SQLite has no pool — the gauge stays at its last
    value (0). Never raises."""
    try:
        engine = getattr(store, "engine", None)
        pool = getattr(engine, "pool", None) if engine is not None else None
        if pool is None:
            return
        DB_POOL.labels(state="size").set(pool.size())
        DB_POOL.labels(state="checked_in").set(pool.checkedin())
        DB_POOL.labels(state="checked_out").set(pool.checkedout())
        DB_POOL.labels(state="overflow").set(pool.overflow())
    except Exception:  # metrics must never break a request
        logger.debug("metrics_db_pool_failed", exc_info=True)


def render_metrics() -> tuple[bytes, str]:
    """The ``/metrics`` body: Prometheus text format + content type."""
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
