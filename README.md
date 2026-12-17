# Clinic Voice Receptionist

An AI receptionist for small clinics. It answers patient calls, books,
cancels and reschedules appointments, answers questions about the clinic
(hours, location, doctors, services, fees), and sends appointment
reminders — so no patient call goes unanswered and the front desk stops
drowning in phone duty.

**Website:** https://beats119.github.io/clinic-voice-receptionist

## Try the demo in under 5 minutes

No accounts, no API keys, no phone number needed. The demo runs fully
offline with a deterministic stand-in for the AI.

```bash
git clone https://github.com/Beats119/clinic-voice-receptionist.git
cd clinic-voice-receptionist
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Watch complete patient calls, start to finish:
python -m receptionist.demo --scripted   # book -> reschedule -> cancel
python -m receptionist.demo --voice      # same three calls through the
                                          # voice pipeline (mock audio)
python -m receptionist.demo --scenario faq  # questions only, no booking
python -m receptionist.demo --growth        # ROI + safety + owner digest
python -m receptionist.demo --foreign --country US
                                            # foreign-locale demo (US/UK/…)

# Or play the patient yourself (type your replies; 'quit' hangs up):
python -m receptionist.demo

# See the bookings it made, in your browser:
uvicorn receptionist.app:app --reload
# open http://127.0.0.1:8000
```

Run the tests:

```bash
python -m pytest tests/ -q
# With coverage (CI enforces 90%+ line coverage; the suite is at 92.89%):
python -m pytest tests/ --cov=receptionist --cov-report=term-missing
# Lint (install dev tools first: pip install -r requirements-dev.txt):
ruff check receptionist tests
# Dependency audit (Step 5):
python -m pip_audit -r requirements.txt -r requirements-dev.txt
# Secret scan (gitleaks preferred; grep fallback):
scripts/secret_scan.sh
```

## Trust + growth layer (v1.1)

v1.1 makes the product easier for a clinic owner to trust and buy,
without pretending it is live before the real-world gates pass:

- **Safety guardrails first.** Emergency symptoms (chest pain,
  breathing trouble, unconsciousness, severe bleeding, suicidal
  intent, seizure, stroke signs, etc.) stop normal booking and
  escalate urgently. Diagnosis/prescription/dosage requests get a
  safe refusal plus booking/human-callback offer. Patients who ask
  for a human get a clear handoff outcome. Transcripts redact
  phone numbers, emails and OTP-like codes.
- **Missed-call ROI.** `GET /api/growth/roi` turns the owner's own
  assumptions into recovered bookings, recovered revenue, net gain,
  break-even bookings and payback days. No fake guarantee: the
  inputs belong to the clinic.
- **Owner digest.** `GET /api/growth/owner-digest` summarises
  bookings, cancellations, calls, after-hours saves, estimated
  revenue protected, priority callbacks, no-show risks, recall
  segments (due checkup, lapsed patient, post-treatment follow-up)
  and top actions. Scores are explainable and phone numbers are
  masked.
- **Readiness honesty.** `GET /api/readiness` separates
  `demo_ready` from `live_ready` across safety, database,
  telephony, voice, LLM, billing and WhatsApp — without leaking
  secret values.
- **Demo scenarios.** `GET /api/demo/scenarios` and
  `python -m receptionist.demo --growth` show the sales proof:
  after-hours dental booking, emergency escalation,
  medical-advice boundary, human handoff, missed-call ROI and
  no-double-booking.
- **Sales assets.** See `docs/v2-ship-plan.md`,
  `docs/sales-one-pager.md`, `docs/objection-handling.md` and
  `docs/pilot-offer.md`. The offer is demo-first with a 14-day
  pilot pass bar; no live number is promised until the clinic's
  own Plivo application is approved and one real call passes.

## Foreign-first lane (US/UK first, India backup)

Since 2026-12-17 the first sales lane is foreign independent
implant/Invisalign practices (US/UK, then Canada/Australia/UAE);
India remains the backup lane with its approved Option A pricing
(₹15,000 setup + ₹5,000 first month, see `docs/pilot-offer.md`).
Foreign pricing is **proposed, pending Ashish's approval** — USA
USD 1,500 setup + USD 497 first month, UK GBP 1,200 + GBP 397,
Canada CAD 2,000 + CAD 697, Australia AUD 2,300 + AUD 797, UAE
AED 5,500 + AED 1,797. Do not quote it as final until approved.
Full playbook: `docs/foreign-client-playbook.md`; compliance
checklists: `docs/compliance-us-uk.md`.

Locale, compliance, and ROI are country-aware:

```bash
# Foreign-locale demo with fictional callers (never real patient data):
python -m receptionist.demo --foreign --country US   # also UK, CA, AU, AE

# Country compliance readiness — what gates remain before live calls:
#   GET /api/compliance/readiness?country=US
#   GET /api/compliance/readiness?country=UK

# Missed-call ROI in the clinic's currency via the country parameter:
#   GET /api/growth/roi?country=US
#   GET /api/growth/roi?country=UK
```

Check `python -m receptionist.demo --help` for the exact flags in
your build. Honest live limits for foreign pilots:

- **Not HIPAA compliant and not UK GDPR compliant today.** A live
  US pilot needs signed BAAs with every vendor touching PHI,
  state recording-consent setup, access logs, retention terms, and
  an incident contact; a live UK pilot needs a UK GDPR DPA, lawful
  basis, residency/transfer terms, and recording transparency.
  See `docs/compliance-us-uk.md` for the full gate lists and the
  must-not-claim list.
- **Demos use fictional callers only** — no real patient data in a
  demo, screenshot, or recording, in any country.
- **No live foreign number** until telephony forwarding from the
  practice's existing number is set up, the payment/tax/FX route
  from India is confirmed with CA/bank, the clinic approves the
  greeting/fees/hours in writing, and one real test call in that
  country passes.
- Outreach is one-by-one email/contact-form/LinkedIn to the owner
  or practice manager: no cold WhatsApp to US/UK numbers, no bulk
  blasts, no purchased lists.

## Postgres + auth + multi-clinic (Step 1)

The default run above is the zero-setup SQLite demo. For the real
multi-clinic deployment, point the app at PostgreSQL 16/17:

```bash
# Start a local Postgres (no Docker needed; uses the pgserver wheel):
scripts/local_postgres.sh start
export DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:54399/postgres

# Create the schema (Alembic) — or let the app create it on startup:
alembic upgrade head

# Bring the old SQLite data over (row-for-row verified, idempotent):
python -m scripts.migrate_sqlite_to_postgres

# Create the first login (no self-registration by design):
python -m receptionist.cli create-user --email owner@clinic.in --role owner
# Log in:
curl -X POST localhost:8000/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"owner@clinic.in","password":"..."}'
# Then call the API with:  Authorization: Bearer <access_token>
```

What Step 1 added:

- **PostgreSQL + SQLAlchemy 2 + Alembic.** Every table carries
  `clinic_id`; Row-Level Security policies enforce tenant isolation
  at the database level (verified against the restricted
  `receptionist_app` role — see `docs/decisions.md` DV-4). The
  double-booking race is closed with a per-doctor advisory lock
  (verified with 5 concurrent threads: exactly one wins).
- **Auth.** bcrypt passwords + JWT (15-min access, 7-day refresh),
  roles owner / doctor / receptionist, per-clinic scoping — a user
  only ever sees their own clinic's data. Every dashboard/API route
  requires a token; `/health` and the Twilio webhooks stay public
  by design. `JWT_SECRET` comes from the environment; unset means
  an ephemeral per-process secret (logins die on restart).
- **Audit trail.** Booking create/cancel/reschedule and login
  events are written to an append-only `audit_log` (no
  UPDATE/DELETE policy exists). It never holds full phone numbers
  or transcripts. Owners read it at `GET /api/audit`.
- **Rate limiting.** 120/min on API routes, 10/min on login,
  keyed per-clinic + per-IP (in-memory for now; Redis is the
  production upgrade).
- **Phone numbers are masked in logs** (only the last 4 digits).
- **Deployment artifacts.** `docker-compose.yml` (api, postgres,
  redis, caddy) and a `Dockerfile` — **not run here** (no Docker on
  the build VM); validate them on the VPS. Provisioning on the VPS:
  `python -m scripts.provision_postgres` (owner URL +
  `APP_DB_PASSWORD`), then run the API as the restricted role.
- **SQLite fallback stays.** With `DATABASE_URL` unset, everything
  above still works on the single-clinic SQLite store (auth users
  in `auth.db`); the audit trail and RLS are Postgres-only.

Full rationale and deviations: `docs/decisions.md` (DV-1…DV-15),
including the MCP assessment (no MCP in Step 1 — it fits Step 2's
voice tools) and why `fastapi-users`/`passlib` were not used.

## Voice pipeline + Plivo + MCP (Step 2)

Step 2 adds the streaming voice path on top of Step 1. The pipeline
is Pipecat (`receptionist/voice_pipeline.py`): STT -> the same
deterministic conversation state machine -> TTS, with barge-in.
Plivo is the primary telephony route; Twilio stays as a fallback.

```bash
# Choose providers with env vars (all optional — unset means the
# stub, and the demo still runs with zero keys):
export LLM_PROVIDER=gemini GEMINI_API_KEY=...        # or ollama (Qwen 14B)
export STT_PROVIDER=sarvam SARVAM_API_KEY=...        # or deepgram
export TTS_PROVIDER=sarvam                           # or kokoro (open source)
export PLIVO_AUTH_TOKEN=... PLIVO_AUTH_ID=...
export PLIVO_STREAM_URL=wss://your-server/plivo/stream

# Plivo: point the number's Answer URL at /plivo/answer (POST) and
# its Hangup URL at /plivo/hangup. Webhooks are verified against the
# Plivo V3 HMAC signature and rate-limited; a dialled number the
# clinic doesn't own falls back to the default clinic with a warning.
# The media stream (/plivo/stream) feeds the Pipecat pipeline.
```

Provider order is Gemini Flash-Lite -> Ollama Qwen 14B
(`qwen2.5:14b`, `llama3.1` still selectable) -> stub (dead-man's
switch only). STT is Sarvam Saaras `saaras:v4` with Deepgram Nova-3
as the fallback; TTS is Sarvam Bulbul `bulbul:v4-flash` with
Kokoro-82M (open source, CPU) as the fallback. `faster-whisper` is
batch/offline only and is not on the live path.

### MCP server

```bash
# stdio (single tenant — an operator JWT, e.g. from POST /auth/login):
export MCP_TOKEN="$(curl -s -X POST localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"owner@clinic.in","password":"..."}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')"
python -m receptionist.mcp_server
# streamable HTTP (every call authenticates with its own Bearer <redacted>
python -m receptionist.mcp_server --http   # 127.0.0.1:8001 by default
```

Seven tools, all scoped to the caller's clinic and audited:
`list_free_slots`, `book_appointment`, `reschedule_appointment`,
`cancel_appointment`, `list_appointments`, `send_reminder`,
`get_clinic_info`. They reuse the same booking service and store
layers as the HTTP API — no duplicated booking logic. There is no
MCP client: the voice pipeline calls the booking logic in-process,
and Plivo/Sarvam/Deepgram/Gemini expose REST APIs, not MCP servers
(see `docs/decisions.md` DV-18). Since Step 3 the MCP server is
also mounted in the FastAPI app at `/mcp/` (streamable HTTP, same
process as the dashboard); the standalone server above still
works for clients that want a separate process.

## Next.js dashboard + landing page (Step 3)

The product dashboard and landing page live in `frontend/`
(Next.js 15.5.29 App Router + TypeScript strict + Tailwind v4 +
shadcn-style components + Recharts). The old plain-HTML dashboard
at `GET /` still exists, but the Next.js dashboard is the product
dashboard now.

```bash
cd frontend
npm install
npm run dev        # needs the FastAPI backend running (see BACKEND_URL)
npm run build && npm run start   # production
npm test           # Vitest + Testing Library (29 tests)
npm run lint       # ESLint (Next core-web-vitals + TypeScript)
```

Set `BACKEND_URL` (default `http://127.0.0.1:8000`) in
`frontend/.env.local` — see `frontend/.env.example`. The browser
never talks to FastAPI directly: login sets httpOnly session
cookies via Next.js route handlers, and all dashboard API calls
go through the same-origin `/api/backend/*` proxy, which attaches
the Bearer token server-side and refreshes it once on a 401.
Tokens are never in localStorage or JavaScript (DV-28).

Pages: public landing (`/`: hero, features, how-it-works, pricing
₹5,000/month + ₹15,000 one-time setup, FAQ, footer) and the
authenticated dashboard — overview (stats, 14-day bookings chart,
call-outcome chart, subscription card), appointments (list, filter
by status/doctor, book / reschedule / cancel), call logs
(transcripts + outcomes), per-clinic settings (owner edits,
others read-only), billing (owner only: plan, status, next billing
date, payment history, subscribe — Step 4), audit log and users
(owner only).

### Per-clinic settings + DV-9 fix

Booking validation now uses each clinic's own stored config
(doctors, hours, working days, slot length, timezone) instead of
`config.yaml` — `config.yaml` is only the seed for the default
clinic. The dashboard settings page edits that config
(`GET/PATCH /api/clinic/settings`, owner-only writes), and the
API, the MCP tools and the voice paths all enforce it. The
subscription card reads the stored status honestly: until Step 4
wires Razorpay it shows "Billing not configured", never a faked
paid status (DV-30).

### STT benchmark (Sarvam vs Deepgram — no verdict yet)

```bash
python scripts/stt_bench.py --providers stub,noisy,sarvam,deepgram
```

50 Hindi/Hinglish booking utterances (names, dates, doctors,
symptoms, code-switching) scored on WER + latency + cost. It runs
today against stub/fake adapters to prove the harness works; the
live comparison needs real keys and real audio (`--audio-dir` with
`<id>.wav` files) — do not quote a verdict until then (DV-17).

## Razorpay billing + WhatsApp reminders (Step 4)

The offer is **₹5,000/month per clinic + a ₹15,000 one-time setup
fee** (pricing A). Billing is Razorpay Subscriptions + UPI AutoPay;
reminders go out on WhatsApp first (Meta Cloud API utility
template), with the existing Twilio SMS as fallback.

### Billing setup

```bash
# In the environment (never in config.yaml or git):
export RAZORPAY_KEY_ID=rzp_test_...
export RAZORPAY_KEY_SECRET=...
export RAZORPAY_WEBHOOK_SECRET=...   # from the Razorpay dashboard
export RAZORPAY_PLAN_ID=plan_...     # optional: created via the API if unset
export BILLING_ENFORCED=true         # default false: demo mode, clinics run ungated
```

With no keys, billing reports "not configured" and every billing
call fails closed — the subscribe endpoint answers 503, never a
fake checkout. The owner subscribes from the dashboard Billing
page (`/dashboard/billing`, owner only), which opens Razorpay's
checkout/payment link (`short_url`) to authorise the UPI AutoPay
or card mandate. The clinic becomes `active` only when Razorpay
reports `subscription.activated` on the webhook — creating the
subscription does not activate it. Fees (plan figures, re-check
before budgeting): 2% domestic gateway + 0.99% subscription fee
on card recurring + 18% GST on the fees; RBI auto-debit cap
₹15,000 without re-authentication (the ₹5,000 charge is inside
the cap). The ₹15,000 setup fee is a separate one-time charge at
onboarding, not part of the recurring plan (DV-38).

Webhooks: point Razorpay at `POST /razorpay/webhook`. Every event
is verified (HMAC-SHA256 over the raw body, `X-Razorpay-Signature`)
and deduplicated on Razorpay's event id — a replayed delivery is
acknowledged but applies nothing twice. With no webhook secret
the endpoint refuses everything (503). Handled events:
`subscription.activated`, `subscription.charged`,
`subscription.cancelled`, `subscription.completed`,
`payment.failed`, `payment.captured`. A failed payment moves the
clinic to `past_due` with a **7-day grace window** (DV-37): the
service keeps running inside the window, and past it bookings,
rescheduling, voice calls and the mutating MCP tools refuse
politely (API: 402; voice: a spoken message; MCP: a tool error).
Cancelling a booking is never gated. `GET /api/billing` (owner
only) returns the plan, the stored status, the next billing date,
the grace dates, and the payment history — which is the stored
webhook events (`billing_events`); GST invoices live in the
Razorpay dashboard (DV-49). Subscription state is webhook-only:
a settings PATCH carrying subscription fields is ignored (DV-39).

### WhatsApp setup

```bash
export WHATSAPP_PHONE_NUMBER_ID=...
export WHATSAPP_ACCESS_TOKEN=...     # a long-lived system-user token
export WHATSAPP_APP_SECRET=...       # verifies X-Hub-Signature-256
export WHATSAPP_VERIFY_TOKEN=...     # Meta echoes it during setup
# Optional (defaults shown):
export WHATSAPP_TEMPLATE_NAME=appointment_reminder
export WHATSAPP_TEMPLATE_LANGUAGE=en
```

The template to submit to Meta for approval (utility category) is
defined in `receptionist/whatsapp.py`
(`APPOINTMENT_REMINDER_TEMPLATE` — "Hello {{1}}, this is a
reminder from {{2}}…", parameters patient / clinic / doctor /
date-time). Until Meta approves it, no WhatsApp reminder can be
sent; the dispatcher falls back to SMS. Patients are messaged on
WhatsApp only when they opted in — at booking time
(`whatsapp_opt_in: true` on `POST /api/appointments`) or by
replying to a reminder. No opt-in record means not opted in.
Replying STOP / UNSUBSCRIBE / OPT OUT opts out immediately via
the webhook. Delivery statuses (sent/delivered/read/failed) land
in the audit log; failures are `reminder_delivery_failed`.

Reminder dispatch order, per reminder: **WhatsApp** (configured +
opted in) → **SMS fallback** (Twilio sender; MSG91 is a documented
future option, not a built sender) → logged as failed (not marked
sent, retried next run). The reminders CLI reports the channel
per reminder:

```bash
python -m receptionist.cli reminders --send
# - Riya Sharma (9876543210): Dr. Ananya Rao, Sun 15 Nov 01:31 AM [whatsapp]
# Sent 1 reminder(s).
```

### Compliance (DLT / WhatsApp)

Step 4 builds no non-compliant path, but registration is still
open (Step 5 formalises it): outbound SMS reminders in India
need DLT-registered templates/headers under TRAI TCCCPR 2018, and
WhatsApp reminders need the Meta template approval + patient
opt-in above. Reminders are 1:1 appointment reminders only —
there is no bulk/blast capability, and the API rate limits apply
per clinic. The Plivo reseller rule is unchanged: each clinic
needs its own approved Plivo application/number — do not promise
a clinic a live number until its application is approved.

Step 5 adds the code side (`docs/compliance-dlt.md` — the full
operator checklist): the dispatcher enforces the DND/blocklist
(`dnd_blocklist` table — a blocked number is never messaged on
any channel), the approved-template registry (`message_templates`
— only `approved` templates send on WhatsApp), and the
09:00–21:00 IST sending window as a configurable guard
(`DLT_ENFORCE_SENDING_WINDOW`, default off — transactional
reminders are exempt; see the doc for the reasoning). Retention
policy: transcripts/recordings 90 days, audit 1 year, billing
events 8 years (GST), blocklist never purged — the purge job
itself is still to be scheduled (DV-58). Registration itself
(Principal Entity, 2–4 business days; headers/templates; the
pilot clinic's own Plivo application) remains the operator's
step — the code cannot register for you.

## Hardening (Step 5): monitoring, backups, load test, security

### Monitoring

```bash
# Prometheus scrapes GET /metrics (counters + histograms, no PII):
curl localhost:8000/metrics
# Grafana dashboard + Prometheus alerts + Uptime Kuma monitors live
# in monitoring/; all three services are in docker-compose.yml.
# Sentry is env-gated: no SENTRY_DSN means disabled, never a crash.
export SENTRY_DSN=https://...@o0.ingest.sentry.io/...
```

`GET /metrics` exposes HTTP request counts/latency (p50/p95),
bookings created/cancelled/conflicts, call outcomes, STT/TTS/LLM
latency histograms, webhook successes/failures by provider, DB
pool state, and reminder sends by channel. The Grafana dashboard
(`monitoring/grafana/dashboard.json`) charts call volume, latency
p50/p95, error rate and billing events; alerting rules
(`monitoring/prometheus/alerts.yml`) cover call failure rate,
p95 latency, Postgres disk, webhook failures and API-down. Uptime
Kuma monitors (`monitoring/uptime-kuma-monitors.json`) check
`/health`, `/metrics`, the dashboard and the three webhook
endpoints. In production, restrict `/metrics` at the reverse
proxy to the monitoring network — it is public by necessity
(Prometheus scrapes without a login).

### Backups

```bash
DATABASE_URL=... BACKUP_DIR=./backups scripts/backup.sh
# -> clinic-<timestamp>.dump + .manifest.json (row counts + SHA-256)
DATABASE_URL=... scripts/restore_verify.sh [dump]
# -> restores into a throwaway DB, compares row counts, PASS/FAIL
```

Nightly `pg_dump` (custom format) + manifest, 30-day retention
pruning, monthly restore test (mandatory — an untested backup is
not a backup). WAL archiving + off-site copy to S3-compatible
India-region storage is the production step — see the config
template in `scripts/backup.env.example`. Schedule with cron on
the VPS (example in the script headers); do not create the cron
here.

### Load test

`scripts/load_test.sh race|sustained` (Locust) and
`tests/test_step5_load.py` (pytest, live server). Numbers on the
build VM: 50-way booking race → exactly 1 winner, 49×409, 0×5xx;
200-request sustained load → 0×5xx, p50 ~1.3–1.6 s, p95 ~2.4 s;
one clinic's spike never starves another (per-clinic rate limits);
5 simultaneous mocked-audio voice sessions all book. Full
numbers, machine limits and what breaks first:
`docs/load-test.md`.

### Security

`SECURITY.md` is the security policy: threat model, controls per
layer, how to report a vulnerability, and the residual risks
stated plainly (no WAF, no pen-test, demo-mode bypasses,
single-VPS blast radius, no real KMS). Nothing in this repo
claims the system cannot be hacked. Highlights: security headers
on every response, CORS same-origin by default, HS256 JWT pinned
with env-only secret, all webhooks signature-verified, exact
dependency pinning, `pip-audit` + `gitleaks` evidence in the
Step 5 report. Production checklist before real patients:
Postgres + restricted role + `JWT_SECRET` + `PLIVO_AUTH_TOKEN` +
`BILLING_ENFORCED=true` + Razorpay/WhatsApp secrets set.

## Timezones

The clinic's timezone is `clinic.timezone` in `config.yaml`
(default `Asia/Kolkata`). Every time a patient sees is in that
zone; every time in the database is UTC. A time typed without a
zone (including a booking made through the API) is read as
clinic-local time, never as UTC and never as the server's local
time — so moving the server to another timezone can never shift an
appointment. A bad timezone name fails at startup with an error
that names the field (`clinic.timezone`).

## What is tested — and what is not yet tested live

Tested here, with 453 pytest tests (453 passed, coverage 92.89%,
ruff clean): everything Step 1 tested, plus the
Pipecat voice pipeline end to end with mocked audio (book ->
reschedule -> cancel via voice turns, including barge-in), the
Plivo webhooks (happy path, unknown-number fallback, forged
signature -> 403, V3 + Ma-V3 signatures) and the media-stream
WebSocket end to end (mock mu-law audio -> `playAudio` reply),
tenant resolution by dialled number on Postgres, the STT/TTS/LLM
adapter fallbacks with keys unset (Sarvam, Deepgram, Kokoro, Gemini,
Ollama Qwen, chain order), the MCP tools (happy path, cross-tenant
refusal, unauthenticated refusal, audit rows, in-memory client),
the STT bench harness, the voice demo, and — new in Step 3 — the
per-clinic config enforcement (two clinics with different
doctors/hours/days enforced independently), the settings API
(owner-only writes, bad patches rejected whole), the
reschedule/cancel endpoints, and the mounted `/mcp` endpoint
(initialize -> tools/list -> authenticated tool call). New in
Step 4: Razorpay webhook signatures (valid accepted, wrong secret
rejected, replayed event id ignored, malformed body -> 400),
the subscription lifecycle (activated -> active, payment.failed
-> past-due -> 7-day grace -> gated, charged -> active again,
cancelled / completed -> service ends), gating on the booking API
(402), the voice paths (spoken refusal, no Gather/stream) and the
MCP tools, the subscribe flow (fake client: creates but does not
activate; unconfigured -> honest 503), settings PATCHes that
cannot flip subscription state, and WhatsApp (template payload
shape, opt-in respected, opt-out never messaged, failure -> SMS
fallback, STOP replies, delivery-status audit rows, webhook
signature checks, CLI channel reporting). The
frontend adds 29 Vitest tests (login form, booking form
validation, settings form, appointments table, billing card,
API client 401 -> refresh -> retry). New in Step 5: DLT
compliance (sending window, DND/blocklist, approved-template
registry, masked-phone logging), monitoring (`/metrics` counters
move after a booking and a failed webhook; Sentry PII scrubbing),
backup/restore round-trip (row counts match the manifest),
load tests (50-way race → exactly 1 winner; sustained load p95
~2.4 s, 0×5xx; per-clinic rate-limit isolation; 5 simultaneous
voice sessions), and security (headers on every response, CORS
rejects unknown origins, auth bypass on every protected route
class, injection/XSS-shaped inputs, webhook re-verification, RLS
re-verification). `pip-audit` finds 3 vulnerabilities in 2
packages with no fix available (accepted risks — see
`SECURITY.md`); `gitleaks` finds no leaks in 16 commits.

**Not yet tested live** (do not claim otherwise): a real Plivo
phone call, real Sarvam/Deepgram/Gemini (no keys exist), real audio
latency, and Pipecat on the VPS. The Twilio webhooks and SMS sender
are implemented and exercised against mocks only — verify with one
real number and one real call before turning them on for patients.
The Ollama adapter is exercised against a mocked HTTP layer only;
run `python -m receptionist.cli doctor` with Ollama up to check it.
The Sarvam-vs-Deepgram comparison has no verdict yet (see above).
No real Razorpay account, plan, webhook delivery or payment exists
yet, and no real WhatsApp Business account, approved template or
real WhatsApp/SMS delivery has happened — billing and WhatsApp
are verified against hand-signed mock webhooks and fake clients
only (see "Razorpay billing + WhatsApp reminders" above).

## What it does

| Task | How it works |
|---|---|
| **Book** | Greet → understand intent → collect name, phone, reason, preferred time → offer free slots → confirm → save. |
| **Cancel / reschedule** | Looks the patient up by phone number, lists their bookings, cancels or moves the chosen one. |
| **Answer FAQs** | Hours, location, services, doctors, fees — answered from your `config.yaml`, never invented by the AI. |
| **Remind** | `python -m receptionist.cli reminders --send` reminds patients whose appointment is within 24 hours — WhatsApp first (opted-in patients only), SMS fallback. Each patient is reminded once; the CLI reports the channel per reminder. |
| **Log every call** | Full transcript + outcome saved in the database, viewable at `/api/calls` (login required). |
| **Audit trail** | Booking and login events in an append-only audit log, viewable at `/api/audit` (owners only). |

Conflict detection is enforced in the database layer: two appointments
for the same doctor can never overlap. Different doctors at the same
time is fine. Back-to-back slots are fine. The clinic's closed days
(Sundays by default) can never be booked.

## Connect a real phone number (Plivo primary, Twilio fallback)

> Updated 2026-11-25: this section previously described Twilio-only
> turn-based voice (`/voice`, TwiML). The v1.0.0 rebuild is Pipecat
> streaming voice with Plivo primary and Twilio as fallback only.
> Do not buy a Twilio +1 number for Indian patients — Twilio lists
> no Indian local number, so a patient would dial at international
> rates. A pilot clinic also needs its own approved Plivo
> application first (reseller rule — see
> `~/workspace/clinic-pilot-message-draft.md`); no live number is
> promised until that is approved and one real call is verified.

1. Create a Plivo account and buy an Indian phone number.
2. Deploy this app somewhere public (a small VPS is enough) and set
   the number's **Answer URL** to `https://your-server/plivo/answer`
   (POST) and its **Hangup URL** to
   `https://your-server/plivo/hangup`, with the media stream at
   `wss://your-server/plivo/stream` (see "Voice pipeline + Plivo +
   MCP" above for the env vars).
3. That's it. When a patient calls, Plivo streams the audio to the
   Pipecat pipeline and the patient hears the replies, with
   barge-in. The old Twilio `/voice` webhook still exists as a
   fallback only.

Reminders go on WhatsApp first (opted-in patients only), with SMS
as fallback. For the SMS fallback, set these environment variables
and the reminder job will send real texts instead of printing them:

```bash
export TWILIO_ACCOUNT_SID=AC...
export TWILIO_AUTH_TOKEN=...
export TWILIO_FROM_NUMBER=+1...
python -m receptionist.cli reminders --send
```

## Point it at a real local model (Ollama)

The demo uses a deterministic stub so it runs anywhere. To use a real
model running on your own machine (no cloud, no API key):

```bash
ollama serve
ollama pull qwen2.5:14b
```

Then in `config.yaml`, set `llm.provider: "ollama"` (and
`ollama_model` if you use a different model). Check it with:

```bash
python -m receptionist.cli doctor
```

If Ollama is unreachable, the receptionist falls back to the
deterministic rules instead of failing the call — a patient on the
phone must never hear an error because a model is down.

## Configure it for a clinic

Edit `config.yaml`: clinic name, phone, address, hours, doctors,
services, consultation fee, working days/hours, slot length. Or
override the important bits with environment variables:
`CLINIC_DB_PATH`, `LLM_PROVIDER`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`.

## Project layout

```
config.yaml                  clinic details, hours, doctors, LLM choice
alembic/                     database migrations (Postgres)
receptionist/
  config.py                  YAML + env-var settings (DATABASE_URL, JWT_SECRET)
  models.py                  SQLAlchemy 2 models + RLS policies (Postgres)
  pgstore.py                 Postgres store (multi-clinic, audit, advisory lock)
  auth.py                    bcrypt + JWT, roles, per-clinic scoping
  store_factory.py           picks Postgres vs SQLite fallback
  ratelimit.py               per-clinic + per-IP rate limits
  db.py                      SQLite storage + conflict rule (fallback)
  slots.py                   slot generation + understanding "tomorrow 10:30"
  faq.py                     clinic answers (deterministic, from config)
  adapters.py                STT / LLM / TTS interfaces; stub + Ollama
  conversation.py            the call state machine (greet -> confirm)
  safety.py                  emergency/medical/human guardrails + PII redaction
  growth.py                  ROI, owner digest, recall, readiness, demo scenarios
  reminders.py               due-reminder logic
  sms.py                     SMS sender (stub + Twilio)
  voice_pipeline.py          Pipecat pipeline + Plivo media-stream session
  plivo.py                   Plivo XML, V3 signature, tenant resolution
  booking_service.py         shared booking rules (API + MCP + voice)
  mcp_server.py              MCP server: 7 clinic tools (stdio + HTTP)
  app.py                     FastAPI: dashboard, JSON API, auth, Twilio + Plivo webhooks
  demo.py                    terminal demo of a full patient call
  cli.py                     reminders / slots / doctor / create-user commands
  compliance.py              DLT: sending window, DND/blocklist, template registry
  metrics.py                 Prometheus counters/histograms + /metrics
  sentry.py                  Sentry init (env-gated) + PII scrubbing
scripts/
  migrate_sqlite_to_postgres.py   one-off SQLite -> Postgres migration
  provision_postgres.py           schema + restricted role + seed clinic
  local_postgres.sh               local Postgres 16.2 (pgserver, no Docker)
  stt_bench.py                    Sarvam-vs-Deepgram WER/latency/cost harness
  stt_fixtures.py                 50 Hindi/Hinglish booking utterances
  backup.sh                       nightly pg_dump + manifest (30-day retention)
  restore_verify.sh               restore into a throwaway DB, PASS/FAIL
  secret_scan.sh                  gitleaks-or-grep secret scan
  load_test.sh / locustfile.py    Locust load scenarios (race + sustained)
monitoring/
  grafana/dashboard.json          Grafana dashboard (call volume, latency, errors)
  prometheus/prometheus.yml + alerts.yml   scrape config + alert rules
  uptime-kuma-monitors.json       Uptime Kuma monitor list
tests/                       pytest: booking, FAQ, conversation, reminders, API,
                             auth, tenant isolation, Postgres, rate limits,
                             voice pipeline, Plivo, adapters, MCP, STT bench,
                             per-clinic settings (test_step3_settings.py),
                             Step 5: compliance, monitoring, security, load,
                             backup (test_step5_*.py)
frontend/                    Next.js dashboard + landing (App Router, TS,
                             Tailwind v4, shadcn-style UI, Recharts, Vitest)
docs/index.html              landing page (GitHub Pages) — static fallback;
                             the Next.js landing at frontend/ is the product
                             landing (DV-27…DV-35)
docs/decisions.md            decision log (DV-1…DV-62)
docs/compliance-dlt.md       DLT / TRAI operator checklist + retention policy
docs/load-test.md            load-test numbers + what breaks first
docs/v2-ship-plan.md         v1.1 ship plan + live gates
docs/sales-one-pager.md      owner-facing one-pager
docs/objection-handling.md   honest objection replies
docs/pilot-offer.md          14-day pilot offer + scripts
docs/foreign-client-playbook.md  US/UK-first ICP, scripts, demo, gates
docs/compliance-us-uk.md     HIPAA / UK GDPR checklists, must-not-claim
SECURITY.md                  security policy: threat model, controls, residual risks
docker-compose.yml           VPS deployment (api, postgres, redis, caddy,
                             prometheus, grafana, uptime-kuma)
```

## For clinic owners — the pitch

- **Missed calls are missed patients.** A clinic that doesn't pick up
  loses the patient to the clinic that does. This answers every call,
  24×7, including Sundays and after hours.
- **No-shows cost money.** Every booking gets a reminder 24 hours
  before, automatically.
- **Your front desk gets their day back.** Booking, cancelling and
  "what time do you close?" stop eating staff time.
- **Your data stays yours.** Patient bookings live in your own
  PostgreSQL database (or a local SQLite file in demo mode), on your
  own server. The demo needs no accounts at all; the optional local
  model runs on your own machine, so patient conversations never go
  to a cloud AI company. Each clinic's data is isolated from every
  other clinic's, at the database level.
- **You stay in control.** Every call is logged with a full
  transcript. Nothing is booked without the patient confirming it.

## Honest limitations (v1.1)

- Real voice is Plivo (primary) / Twilio (fallback); both are
  implemented and exercised against mocks only — verify with one
  real number and one real call before turning them on for patients.
  No real Sarvam/Deepgram/Gemini call has been made (no keys exist),
  and the Sarvam-vs-Deepgram comparison has no verdict yet.
- The dashboard has not been tested in a real browser yet — three
  attempts on the build VM all failed (apt stuck, CDN download
  rejected, browser install needs a user approval the build agent
  cannot give; see `docs/decisions.md` DV-62). The UI smoke test
  is scripted curl against the production build (login, list, book,
  reschedule, cancel, settings, audit all verified through the
  Next.js proxy). Check the pages render and behave correctly in a
  real browser before showing the dashboard to a clinic (DV-35).
- The stub "AI" understands common phrasings, not every way a person
  can say something. The Ollama model understands more, but still
  asks for clarification rather than guessing.
- Reminders go out on WhatsApp first (opted-in patients) with SMS
  fallback, but both are exercised against mocks only: no real
  WhatsApp Business account, no approved template, and no real
  SMS/WhatsApp delivery has happened. DLT registration for SMS
  templates is still open (the code gates are built — see
  `docs/compliance-dlt.md` — but the Principal Entity, header and
  template registrations are human steps). The reminder job must be
  run on a schedule (e.g. cron, hourly) — it does not run itself.
- Billing is Razorpay Subscriptions, exercised against hand-signed
  mock webhooks and a fake SDK client only: no real Razorpay
  account, plan, webhook delivery or payment exists yet. Do not
  present the billing page as live payments until a real
  subscription has been created and a real webhook received.
- Multi-clinic data isolation is built and verified, and since
  Step 3 the API validates doctors/hours against each tenant's own
  stored config (DV-9 fixed) — see `docs/decisions.md` DV-29.
- The audit trail and RLS need Postgres; the SQLite fallback has
  neither (login events go to the application log instead).
- Postgres was verified on a real local PostgreSQL 16.2 server
  (pgserver wheel), not on the VPS — `docker-compose.yml` has not
  been run anywhere yet. Real Plivo/Sarvam/Gemini are later steps.
- Security: no WAF, no pen-test, single-VPS blast radius, no real
  KMS, and 3 pip-audit findings with no fix available (accepted
  risks — see `SECURITY.md`). Do not present the system as
  unhackable; it is hardened, not proven.
- Times are stored as UTC and shown in the clinic's timezone
  (`clinic.timezone` in `config.yaml`, default Asia/Kolkata).
- Foreign pilots are not live: no HIPAA BAAs, UK GDPR DPA, foreign
  telephony number, or confirmed cross-border payment route exists
  yet, and foreign pricing is proposed pending Ashish's approval.
  The foreign demo/readiness/ROI surfaces are for fictional-caller
  demos and gate tracking only — see "Foreign-first lane" above and
  `docs/compliance-us-uk.md`.
