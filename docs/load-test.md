# Load test (Step 5)

Measured 2026-11-14 on the build VM (shared 1.5 CPUs, 6 GB RAM,
local Postgres 16.2 via pgserver, stub STT/TTS/LLM adapters, single
uvicorn worker). All numbers are machine-bound — the point is
correctness under load and the shape of the limits, not absolute
speed. Reproduce with `scripts/load_test.sh` (Locust) and
`pytest tests/test_step5_load.py`.

## Scenarios and results

### 1. Concurrent booking race — 50 attempts, one slot

- pytest (`test_50_way_booking_race_exactly_one_wins`): **exactly
  1×200, 49×409, 0×5xx**. The per-doctor advisory lock (DV-5)
  holds at 50-way concurrency.
- Locust (`BookingRaceUser`, 50 users, 20 s): 3,034 requests,
  0 failures as defined (200/409/429 all expected), p50 170 ms,
  p95 310 ms, 153 req/s. Exactly one booking won the slot (verified
  in the DB afterwards: one booked row for the race slot).
- Note: most Locust race requests are fast 409/429 fast-paths, so
  the Locust percentiles are not comparable to the sustained-load
  percentiles below.

### 2. Sustained API load — 200 requests across endpoints

- pytest (`test_sustained_api_load_p95_and_zero_errors`, 20
  threads, fresh client per request): **n=200, 0×5xx, p50 ~1.3–1.6 s,
  p95 ~2.4 s, p99 ~2.9 s, max ~2.9 s** (two runs: p50 1,572 ms then
  1,311 ms; p95 2,399 ms then 2,419 ms). Status mix: 173×200,
  27×422 (slots outside clinic hours — client errors, not server
  errors), 0×409 (distinct slots), 0×5xx.
- Locust (`SustainedUser`, 20 users, 60 s): 8,137 requests,
  served-request medians ~10 ms (reads p95 ~45 ms, writes p95
  ~50 ms, `/health` p95 ~36 ms) — but **4,750 of 4,833 list calls
  were 429** (see §3). The pytest p50 (~1.6 s) vs Locust median
  (~10 ms) gap is the harness: pytest opens a fresh httpx client
  (new TCP connection) per request from 20 threads on the same
  shared CPUs as the server, while Locust reuses keep-alive
  connections. Treat the pytest numbers as the pessimistic bound
  and the Locust served-request numbers as the per-request cost
  once connected.

### 3. Per-clinic rate limits under load — one clinic's spike

- pytest (`test_one_clinic_spike_does_not_starve_another`): clinic
  A firing 130 requests past its 120/min budget gets 429s, while
  clinic B (same IP, different token) keeps getting **200s**.
  Per-clinic keying (DV-13) works.
- Locust sustained run confirms the same limit from the other
  side: 20 users sharing **one clinic + one IP** are capped at the
  120/min bucket (~2 req/s served), so 58% of requests in that run
  were 429. That is the limiter working as designed, not a failure
  — but it is also the binding constraint to understand before
  promising throughput: dashboard traffic reaches FastAPI through
  the Next.js proxy, so all users of one clinic share one bucket
  (120/min per clinic). A clinic with a busy front desk doing
  >2 dashboard actions/second sustained will see 429s and should
  get its limit raised (or a second clinic bucket).

### 4. Voice pipeline concurrency — 5 simultaneous sessions

- pytest (`test_voice_pipeline_concurrency_five_simultaneous_calls`,
  mocked audio, stub adapters): **5/5 sessions reach `booked`**,
  no cross-talk between sessions. Each session runs the full turn
  flow (greet → name → reason → time → confirm) through
  `VoicePipeline.handle_audio`.

## What would break first at scale

1. **The per-clinic rate limit (120/min)** — hit first, by design,
   for any single-IP burst (see §3). It is a policy knob, not a
   capacity wall.
2. **Single uvicorn worker + single Postgres on one VPS.** One
   worker means one Python process serves everything; a slow
   provider call (Sarvam/Gemini timeout) blocks that worker's
   event loop for other requests. Next step at real scale: 2–4
   uvicorn workers behind Caddy + PgBouncer, and the voice worker
   on its own container/host (already the plan in the research
   report §8).
3. **In-memory rate limiting.** Buckets live per process (DV-59):
   correct for one worker, wrong the moment there are two. Redis
   backing is required before multi-worker deploys.
4. **No connection pooling beyond SQLAlchemy's defaults**
   (pool_size=5, max_overflow=10). At >~15 concurrent DB-heavy
   requests, threads queue on the pool — visible in the pytest
   sustained p95. PgBouncer + a higher pool is the fix.
5. **Voice concurrency is untested live.** 5 mocked-audio sessions
   pass; 5 real Pipecat sessions with real STT/TTS/LLM (network
   latency, provider rate limits) are a different load profile and
   have never run. The pilot's 5-call pass bar is the first real
   measurement.

## How to re-run

```bash
# pytest (needs local Postgres — scripts/local_postgres.sh start)
python -m pytest tests/test_step5_load.py -q

# Locust, race then sustained (needs local Postgres + a load login;
# the script mints a token so users don't hit the login limit)
DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:54399/postgres \
  scripts/load_test.sh race
DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:54399/postgres \
  scripts/load_test.sh sustained
# Results land in load-test-results/ (csvs + summaries).
```
