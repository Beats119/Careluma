# Careluma operations & scaling runbook

How Careluma is deployed, backed up, scaled and recovered.
Companion docs: `docs/load-test.md` (measured load behaviour),
`SECURITY.md`, `.env.example` (the authoritative list of config
slots — this runbook summarises, it does not replace it).

**Honesty rules for this document.** Numbers marked *measured*
come from a named run on named hardware. Everything else is a
plan or an *assumption*, labelled as such. There is no live
production deployment yet (the public landing page in `docs/` is
static; the API/voice service is not deployed), so nothing here
claims production traffic, uptime or capacity that has not been
observed.

**What "users" means here (assumption).** Scaling stages below
count *clinic dashboard users* (staff accounts across clinics),
not concurrent phone calls. Voice concurrency is a separate
dimension with its own limits (provider rate limits, per-call
STT/TTS/LLM latency) and is called out separately where it
binds. 10k dashboard users does **not** imply 10k simultaneous
calls, and this runbook makes no such claim.

---

## 1. Deploy topology (as defined in `docker-compose.yml`)

Single VPS, Docker Compose, everything on one host:

```
                         ┌──────────── VPS ────────────────────────────┐
  patients (phone) ─────►│  Caddy (:80/:443, TLS)                      │
  clinic staff (web) ───►│    └─► api  (FastAPI/uvicorn :8000,         │
  telephony webhooks ───►│          1 worker)                          │
                         │          ├─► postgres:16  (clinic DB, RLS;  │
                         │          │    api connects as restricted    │
                         │          │    `receptionist_app` role)      │
                         │          └─► redis:7  (reminders; future    │
                         │               Redis-backed rate limits)     │
                         │  prometheus ──scrapes──► api /metrics       │
                         │  grafana (127.0.0.1:3000 only)              │
                         │  uptime-kuma (127.0.0.1:3001 only)          │
                         └─────────────────────────────────────────────┘
  docs/ landing page ──► static hosting (GitHub Pages), no API calls
                         except the in-browser demo engine
```

Facts from the compose file, worth knowing before touching it:

- Only Caddy publishes public ports. Grafana and Uptime Kuma bind
  to `127.0.0.1` — reach them over an SSH tunnel, never by
  opening the ports.
- The API connects as the restricted `receptionist_app` role, not
  the DB owner; that is what makes the row-level-security
  policies enforce tenant isolation. Provisioning (schema, role,
  seed clinic) runs once as the owner:
  `docker compose run --rm api python -m scripts.provision_postgres`.
- The Next.js frontend (`frontend/`) is **not** yet a compose
  service; dashboard traffic currently reaches FastAPI through
  the Next.js proxy in dev. Adding it as a service behind Caddy
  is a deploy step still to do.
- The voice worker likewise has no separate service yet; voice
  webhooks land on the API process. Splitting it out is a
  scaling step (§4), not current state.
- Local dev needs none of this: with `DATABASE_URL` unset the app
  runs on SQLite with stub STT/TTS/LLM adapters and zero
  accounts. SQLite is a dev/demo mode, never a production one.

### Deploy / update procedure

```bash
# On the VPS, in the repo checkout. Secrets come from the
# environment / host secret store, never from git.
export POSTGRES_PASSWORD=... JWT_SECRET=...   # etc, see §2
docker compose build api
docker compose up -d postgres redis            # if not running
docker compose run --rm api python -m scripts.provision_postgres
docker compose up -d
docker compose ps                              # all healthy?
curl -fsS https://<host>/health                # liveness + LLM status
```

Before any deploy: CI green (backend pytest+coverage, frontend
test/lint/build, demo-engine JS tests), a fresh backup taken
(§3), and the previous image/commit identified for rollback (§5).

---

## 2. Environment / config slots (summary)

Authoritative list with comments: **`.env.example`** at the repo
root (being expanded alongside this runbook — if the two ever
disagree, `.env.example` and `receptionist/config.py` win).
Grouped summary of what exists today:

| Group | Slots | Notes |
|---|---|---|
| Database | `DATABASE_URL`, `POSTGRES_PASSWORD`, `APP_DB_PASSWORD` | Unset `DATABASE_URL` = local SQLite demo. Production URL uses the restricted app role; owner password is provisioning-only. |
| Auth | `JWT_SECRET` | Required in production; generate per `.env.example`. Rotating it invalidates live tokens. |
| LLM | `LLM_PROVIDER`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Stub is the default; hosted-provider slots are added here as they are wired. |
| Telephony / voice | `PLIVO_AUTH_ID`, `PLIVO_AUTH_TOKEN`, `TWILIO_AUTH_TOKEN`, `TWILIO_VERIFY_SIGNATURE`, `SARVAM_API_KEY`, `GEMINI_API_KEY` | Webhook signature verification turns on when the provider token is set. |
| Payments | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` | Presence/readiness checks only until billing goes live. |
| Compliance | `DLT_ENFORCE_SENDING_WINDOW`, `DLT_WINDOW_START`, `DLT_WINDOW_END` | See `docs/compliance-dlt.md`. |
| Monitoring | `SENTRY_DSN`, `SENTRY_ENVIRONMENT`, `CORS_ORIGINS` | Sentry is off without a DSN (PII-scrubbed when on). CORS defaults to same-origin + localhost dev. |
| Backups | `BACKUP_DIR`, `BACKUP_RETENTION_DAYS`, `BACKUP_S3_BUCKET`, `BACKUP_S3_ENDPOINT` | See §3. |

Rules: real values live only in the host environment / secret
store; `.env` is never committed; a slot being *present* in
`.env.example` does not mean the integration behind it is live —
several are placeholders whose shape is defined ahead of wiring.

---

## 3. Backup & restore

Implemented today (`scripts/backup.sh`, `scripts/restore_verify.sh`):

- **Backup:** nightly `pg_dump -Fc` (custom format) plus a JSON
  manifest with per-table row counts and the dump's SHA-256.
  No credentials are written to the manifest. Dumps older than
  `RETENTION_DAYS` (default 30) are pruned. The script exits
  non-zero on any failure — a silent failed backup is worse than
  no backup. Cron is created by the operator, not by the repo;
  the exact crontab line is in the script header.
- **Off-site copy:** `BACKUP_S3_BUCKET` / `BACKUP_S3_ENDPOINT`
  slots exist for S3-compatible object storage (India region).
  Until a bucket is actually configured and a copy verified,
  backups live only on the VPS disk — treat that as *no* disaster
  recovery (assumption: single-host loss = data loss today).
- **Restore verification:** `scripts/restore_verify.sh` restores
  the newest dump into a throwaway database, compares every
  table's row count against the manifest, checks a booked
  appointment round-trips, prints PASS/FAIL and drops the
  throwaway DB. Run it after every backup change and at least
  monthly in production. An untested backup is not a backup.
- **Real restore (incident):** stop the API, restore the chosen
  dump into the production database with `pg_restore`, run
  `restore_verify.sh` against it, start the API, check
  `/health` and a known clinic's appointments. Point-in-time
  recovery (WAL archiving) is **not** set up; recovery point is
  the last nightly dump (assumption to revisit before paid
  pilots with real patient data).

SQLite dev databases (`data/*.db`) are not backed up by these
scripts and hold no production data.

---

## 4. Scaling steps: 100 → 1k → 10k users

Baseline knowledge (*measured* 2026-11-14, shared 1.5-CPU VM,
local Postgres, stub adapters, 1 uvicorn worker — full detail
and caveats in `docs/load-test.md`):

- 50-way booking race on one slot: exactly 1 winner, 49×409,
  0×5xx. The per-doctor advisory lock holds.
- Per-clinic rate limit is 120 req/min and is the first limit
  hit under burst — by design. All dashboard users of one clinic
  share one bucket (traffic arrives via the Next.js proxy), so a
  busy front desk can see 429s long before the server is loaded.
- Rate-limit buckets are **in-memory per process**: correct for
  one worker, wrong the moment there are two. Redis backing is
  a prerequisite for multi-worker, not an optimisation.
- SQLAlchemy pool defaults (5 + 10 overflow) queue DB-heavy
  requests beyond ~15 concurrent.
- Voice: 5 simultaneous *mocked-audio* sessions pass. Real
  provider-backed calls have never run concurrently; that
  profile is unmeasured.

### Stage A — up to ~100 users (first clinics, pilot scale)

Current topology as-is. Work items are operational, not
architectural:

1. Deploy the §1 topology on one VPS; frontend as a compose
   service behind Caddy.
2. Nightly backups on + off-site copy configured + one
   `restore_verify.sh` PASS recorded.
3. Sentry DSN set, Uptime Kuma monitors on `/health` and the
   public site, Grafana reachable via SSH tunnel.
4. Raise the per-clinic rate limit for any clinic whose front
   desk legitimately exceeds 120/min sustained (policy knob,
   per clinic — do not raise globally without evidence).
5. Gate: `scripts/load_api.py` against staging (health +
   authenticated list) and the Locust race scenario
   (`scripts/load_test.sh race`) pass with 0 5xx.

### Stage B — ~1k users (many clinics, real call volume)

In dependency order — do not skip ahead:

1. **Redis-backed rate limiting** (Redis is already in compose).
   Until this lands, the API must stay at one worker.
2. **Multiple uvicorn workers** (2–4, assumption: sized to host
   CPUs) behind Caddy; then, if one host saturates, multiple
   API containers/hosts behind the load balancer. API is
   stateless apart from the rate limiter (fixed in step 1) —
   verify no other in-process state creeps in before scaling
   out.
3. **PgBouncer** in front of Postgres + pool sizing reviewed
   against worker count; watch pool-wait in `/metrics`.
4. **Voice worker split** onto its own container/host so a slow
   STT/TTS/LLM provider call cannot stall dashboard requests,
   and vice versa. Measure real concurrent-call capacity here —
   provider quotas, not CPU, are expected to bind first
   (assumption until measured with live providers).
5. **Background jobs** (reminders, retention purge) on a queue
   (Redis-backed) instead of in-request/in-process timers, with
   idempotency keys so retries cannot double-send.
6. Managed Postgres (or a second host with streaming
   replication) once a single VPS disk is the scariest failure
   mode; WAL archiving for point-in-time recovery.
7. Gate: Locust sustained scenario per-clinic buckets modelled
   realistically (many clinics, not one), booking race still
   exactly-one-winner, load test from a *separate* host so the
   generator does not share CPUs with the server (the 2026-11-14
   numbers are pessimistic for exactly this reason).

### Stage C — ~10k users

10k dashboard users is still a modest web workload; the hard
parts are voice concurrency, tenant isolation and operations,
not raw HTTP throughput (assumption — validate at Stage B with
real traffic shape before committing to this stage's spend):

1. API tier: N stateless instances behind a load balancer,
   autoscaling optional; deploys rolling, zero-downtime, with
   DB migrations backward-compatible for one release.
2. Postgres: primary + read replica for dashboard/reporting
   reads; partitioning/archival policy for call logs and audit
   tables (retention rules in `docs/compliance-*.md` bound what
   may be kept); connection budget enforced via PgBouncer.
3. Redis: managed/clustered if it carries rate limits, queues
   and cache — it becomes a tier-1 dependency, so it needs the
   same backup/HA treatment as Postgres.
4. Voice: pool of voice workers, per-provider concurrency caps
   and circuit breakers, graceful degradation to voicemail/
   callback when providers are down; per-clinic call quotas so
   one clinic's spike cannot starve others (same principle as
   the HTTP rate limit).
5. Static/frontend: CDN for the landing page and frontend
   assets; API responses stay uncached (patient data).
6. Observability: SLOs defined from Stage-B measurements (not
   invented here), alerting on 5xx rate, p95 latency, queue
   depth, provider error rate, backup age; on-call rotation —
   at 10k users "the founder checks Grafana" stops being a plan.
7. Compliance gates before this stage serves real patients at
   scale in each market: BAA/DPA, telephony test calls,
   payment/tax setup (see `docs/compliance-us-uk.md`). Scaling
   the tech does not scale the legal readiness.

At every stage: re-run the booking-race and tenant-isolation
tests under load. Correctness (exactly one winner, no
cross-clinic leakage) is the product; throughput is secondary.

---

## 5. Incident basics

**First five minutes, any incident:**

1. `curl -fsS https://<host>/health` — up? `database_degraded`
   flag? LLM chain status?
2. `docker compose ps` + `docker compose logs --tail=200 api`
   (then `postgres`, `caddy` as indicated).
3. Grafana/Uptime Kuma via SSH tunnel: when did it start, 5xx
   or latency, one clinic or all?
4. Sentry (if DSN set): new exception types since last deploy?
5. Decide: roll back, restart, or fix forward — in that order of
   preference during clinic hours.

**Common cases:**

| Symptom | Likely cause | Action |
|---|---|---|
| `/health` unreachable | Caddy/API down, host down, DNS/TLS | `docker compose ps`; restart failed service; check host + cert expiry |
| 5xx spike after deploy | bad release | Roll back to previous image/commit, redeploy, verify `/health`; debug offline |
| 429s for one clinic | per-clinic 120/min bucket (by design) | Confirm legitimate traffic, then raise that clinic's limit; never disable globally |
| Slow dashboard, DB CPU high | pool saturation, missing index, reporting query | Check pool waits in `/metrics`; PgBouncer/pool tuning (§4B); kill runaway query as owner |
| Calls failing, dashboard fine | telephony/STT/TTS/LLM provider outage or quota | Check provider status + webhook logs; enable fallback provider/voicemail path; tell affected clinics |
| Data looks wrong / lost | bad migration, accidental delete | Stop writes (stop API), restore last verified backup (§3), verify, then reopen |
| Backup job failing | disk full, credentials, pg_dump missing | Fix same day — every day without a backup widens the loss window; run `restore_verify.sh` after |

**Rollback:** redeploy the previous known-good image/commit
(`docker compose up -d` after checking out that ref). DB
migrations must be backward-compatible for one release so code
rollback never requires a data rollback; if a migration was
destructive, restore from the pre-deploy backup instead.

**Communication:** tell affected clinics what is broken, what
still works (e.g. "dashboard down, phones still answered"),
and when the next update comes. Never speculate about patient
data exposure; if exposure is possible, follow
`docs/compliance-*.md` and get advice before notifying.

**After:** write down timeline, root cause, and the one change
that prevents recurrence; add a monitor for the failure mode if
none fired.
