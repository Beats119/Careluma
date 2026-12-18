# Careluma architecture v2 — real-product target (10k users, future-ready)

Status: target architecture + implemented platform layer (2026-12-18).
Authority note: this document describes the system we are building
toward. Demo-ready ≠ live-ready: no clinic is live until the gates in
§9 pass. Pricing referenced anywhere is the approved founding pricing
(US $997 + $397/mo, UK £797 + £327/mo, India ₹15,000 + ₹5,000).

## 1. What "10k users" means here

Assumptions (labelled, illustrative — recompute with real pilot data):

- 10,000 registered users ≈ 500–1,000 clinics × 10–20 staff/patient
  accounts each, or fewer clinics with more patients. The binding
  constraint is not accounts; it is concurrent calls and dashboard
  requests at clinic opening time.
- Assume 1,000 clinics, each receiving 30 calls/day, 3 minutes each,
  concentrated in a 10-hour day with a 2× morning peak:
  - Calls/day = 30,000; average concurrency ≈ 30,000×3/600 = 150
    simultaneous calls; peak ≈ 300.
  - Voice minutes/day = 90,000. Provider cost, not our CPU, dominates.
- Dashboard/API: assume 5,000 staff, 50 requests/day each = 250k
  requests/day ≈ 3 req/s average, ~30 req/s peak. Trivial for a few
  stateless API replicas; the design goal is correctness and tenant
  isolation, not heroic throughput.
- Data growth: 30k call logs/day with transcripts (~2 KB each) ≈
  60 MB/day ≈ 22 GB/year before retention purge (default 90 days →
  steady state ≈ 5–6 GB). Postgres handles this on one primary for a
  long time; partitioning by month is the escape hatch (§7).

Conclusion: a modular monolith (FastAPI) + Postgres + Redis + a voice
worker pool scales to this comfortably. Microservices would add
operational cost without removing the real bottlenecks (telephony,
STT/TTS provider latency/cost, DB write contention on slots).

## 2. Target topology

```
                 ┌────────────┐
   Patients ───► │ Telephony  │ Plivo (IN) / Twilio (US/UK) webhooks+WS
                 └─────┬──────┘
                       ▼
   Browser ──► CDN/Next.js ──► API replicas (FastAPI, stateless, N×)
   (dashboard)                    │  request-id, auth, rate-limit (Redis)
                                  ├──► Postgres primary (RLS, pooled)
                                  │      └─ read replica (later)
                                  ├──► Redis: rate limits, idempotency
                                  │    cache, queues, session locks
                                  └──► Queue ──► Workers: reminders,
                                       retention purge, digests, webhooks
   Voice workers (Pipecat) ◄── media streams; scale by concurrent calls
        │  STT → LLM (tools) → TTS, all behind provider registry (§4)
        └──► Booking service (same code path as API; DB-enforced
             no-double-booking)
   Observability: structured JSON logs (request-id, clinic-id),
   Prometheus metrics, Sentry, uptime + synthetic call checks.
```

Key properties:

- **Stateless API**: no in-process conversation/session state that a
  replica needs to share. Call state lives in Redis/DB keyed by
  CallSid/CallUUID with TTL; any replica can take the next webhook.
  (Today: in-process dicts — acceptable single-instance; moving call
  state to Redis is the first scale-out step, §8.)
- **One booking code path** for API, voice, MCP and demo: validation,
  conflict detection and audit are identical everywhere. The database
  is the final arbiter of double-booking (exclusion/unique logic +
  transactions), never application-level checks alone.
- **Workers, not cron-on-API**: reminders, retention, digests and
  outbound webhooks run as queue jobs with retries + dead-letter,
  idempotent by design.

## 3. Multi-tenancy & data

- Every tenant table carries `clinic_id`; app-level scoping is the
  primary defence, Postgres **Row-Level Security** (restricted app
  role, `app.current_clinic_id` GUC, transaction-scoped) is defence
  in depth. Both exist today.
- Secrets are never stored in the DB: per-tenant telephony fields hold
  *references* (vault/env key names) only.
- Connection pooling: SQLAlchemy pool per replica (today 5+10);
  at >4 replicas put PgBouncer (transaction mode) in front and keep
  per-replica pools small. Budget: replicas × pool ≤ Postgres
  `max_connections` × 0.8.
- Indexes follow query patterns: appointments by
  (clinic, status, start) and (clinic, doctor, start); call logs and
  audit by (clinic, created_at); idempotency by (clinic, key) unique.
- Migrations: Alembic, expand→migrate→contract for zero-downtime;
  never a destructive migration in the same deploy as code that needs
  the old shape.
- Backup/restore: `pg_dump` schedule + restore verification script
  exist; production adds PITR (WAL archiving) and a quarterly restore
  drill. A backup that has never been restored is a hope, not a backup.

## 4. Provider abstraction (the slots Ashish fills)

Every external capability sits behind a registry slot with the same
shape: **selected provider, kind (stub | local | hosted | api),
configured? (boolean only), missing env names, fallback chain**.
Readiness endpoints report booleans and env *names* — never values.

| Slot | Stub (demo) | Local | Hosted (self-run model) | API |
|---|---|---|---|---|
| LLM | deterministic | Ollama | OpenAI-compatible endpoint (vLLM/TGI) | Gemini |
| STT | stub | — | OpenAI-compatible / Whisper server | Sarvam, Deepgram |
| TTS | stub | Kokoro | OpenAI-compatible / Kokoro server | Sarvam |
| Telephony | — | — | — | Plivo, Twilio |
| Messaging | — | — | — | WhatsApp Cloud, SMS |
| Payments | — | — | — | Razorpay (IN), Stripe (foreign) |

Rules:

- The LLM **understands**; deterministic tools/state machines
  **execute** (booking, pricing, emergency routing). No provider can
  invent a price, a slot, or a medical answer.
- Fallback chain per slot (e.g. LLM: hosted → Gemini → Ollama →
  stub). A provider outage degrades the conversation; it never drops
  a call silently or books wrongly.
- Provider choice is config, not code: env-driven (`.env.example`
  documents every slot). Swapping Sarvam↔Deepgram or adding a hosted
  model is a config change + readiness check, not a deploy of new code.
- Per-tenant provider overrides are a later step (clinic's own
  telephony application is already per-tenant by regulation).

## 5. API platform

- Versioning: current routes are unversioned `/api/*` (v1 by
  convention). New breaking changes go under `/api/v2/*`; v1 stays
  until dashboard + integrations migrate. Additive changes (new
  fields/endpoints) are not breaking and need no version bump.
- **Idempotency-Key** on booking creation: same clinic + key + same
  payload replays the original response; same key + different payload
  is a 422. Stored in Postgres (works across replicas), 24h+ retention.
- **Request IDs**: every response carries `X-Request-ID` (echoed if
  the client sent one); logs and error reports join on it.
- **Pagination**: list endpoints accept `limit` (default 100, max 500)
  and `offset`; responses stay JSON arrays for compatibility, with
  `X-Total-Count` where the store can count cheaply.
- **Rate limits**: per-clinic + per-IP (slowapi). In-memory for a
  single instance; `REDIS_URL` switches storage to Redis so limits
  hold across replicas.
- Health: `/health/live` (process up, no dependencies),
  `/health/ready` (DB reachable, not degraded; 503 otherwise),
  `/health` (detailed status incl. provider summary, booleans only).
- Errors: consistent JSON, no stack traces, no patient data in logs
  (phones masked; transcripts never logged).

## 6. Voice pipeline

- Pipecat streaming pipeline: telephony media → STT → conversation
  (LLM + tools) → TTS → media, with barge-in. Voice workers scale
  horizontally by concurrent calls; each call is pinned to one worker
  for its lifetime (media streams are stateful by nature).
- Latency budget (target, illustrative): STT final ≤300 ms after
  speech end, LLM first token ≤600 ms, TTS first audio ≤300 ms;
  end-to-end turn ≤1.2 s. Measure per provider; the registry makes
  A/B by config possible.
- Safety layer runs before/around the LLM on every turn: emergency
  escalation, medical-advice refusal, human handoff, PII redaction,
  AI + recording disclosure. These are deterministic and tested.

## 7. Scaling path beyond 10k

1. API replicas behind a load balancer; call state → Redis (§8.1).
2. PgBouncer; read replica for dashboard/analytics reads.
3. Partition call_logs/audit by month; archive to object storage.
4. Queue workers scale independently; reminder fan-out is embarrassingly
   parallel but rate-limited per provider/tenant.
5. Voice workers per region (telephony locality + latency); provider
   capacity agreements before marketing pushes.
6. Only then consider splitting services (voice, billing) — by
   measured bottleneck, not fashion.

## 8. Known gaps / next engineering steps (honest list)

1. Call conversation state is in-process (Twilio/Plivo dicts) →
   move to Redis with TTL before running >1 API replica for voice.
2. Reminder dispatch is CLI/cron-shaped → queue worker with retries.
3. Hosted LLM/STT/TTS adapters: config slots + registry exist;
   the OpenAI-compatible client adapters land when Ashish picks
   endpoints/models (slots are ready; no fake "connected" claims).
4. Stripe is readiness-only (booleans); real checkout/webhooks are a
   separately approved step. Razorpay path exists for India.
5. Frontend is a dashboard, not yet a self-serve onboarding product:
   clinic signup, number provisioning and billing self-service are
   product work after the first paying pilot.
6. Load numbers in §1 are assumptions. The load script
   (`scripts/load_api.py`) + a staging run with real provider keys
   replace them with measurements before any scale claim is made
   to a customer.

## 9. Live gates (unchanged, non-negotiable)

BAA (US) / DPA (UK) with vendors, recording-consent checks,
retention/deletion + incident process, local telephony with one real
test call per country, real STT/TTS/LLM traffic, payment + tax/FX
paperwork, production hosting with backups/monitoring, and a first
clinic with advance collected. Until then: demo-ready, pilot-sales
ready — not live, not "HIPAA/GDPR compliant".
