# Step 1 decisions (Postgres + auth + multi-clinic)

Style note: same DV-numbered log as the AutoGrader v2 redo. Every
deviation from the research plan
(`~/workspace/research_notes/clinic-receptionist-stack-research-20261112-1143/report.md`)
and the approved decision file (`~/workspace/clinic-stack-decision.md`)
is recorded here with its reason — nothing is silently decided.

## DV-1 — MCP: assessed, not used in Step 1

Khushi asked for "MCPs wherever required". Assessment: MCP (Model
Context Protocol) connects an LLM to *external tools* over a
client/server protocol. Step 1 has no external tool surface: the
database, auth and audit trail are internal code paths, not tools an
LLM should call, and putting the booking store behind an MCP server
would add a network hop and a new attack surface for zero benefit.
Where MCP *does* fit later: Step 2, as the interface the voice agent
uses to call clinic tools (book/reschedule/cancel/FAQ lookup) — one
MCP server exposing those tools, with the Pipecat pipeline as the
client, keeps tool-calling auditable and lets the same tools serve a
future dashboard assistant. Also a candidate in Step 3 for
Next.js-side admin tools. No MCP code was written in Step 1; this
decision is revisited at Step 2.

## DV-2 — Auth library: fastapi-users evaluated, not adopted

The plan recommends Supabase Auth/Keycloak, but no external account
may be created here, so Step 1 needed the best local open-source
option. `fastapi-users` (MIT) was evaluated and rejected: it is
async-only (async SQLAlchemy + async user manager), while this
codebase is synchronous throughout (sync Store, sync FastAPI
endpoints, sync CLI). Adopting it would have forced an async rewrite
of the store and app for no product benefit. Instead Step 1 uses
`bcrypt` directly for password hashing and `python-jose` (JWT,
HS256) for tokens — both mature libraries, no hand-rolled crypto.
Migration path to Keycloak/Supabase Auth (Step 5 or when a second
deployment needs SSO): the `users` table keeps the same shape
(email, role, clinic_id, is_active); the auth dependency
(`receptionist.auth.get_current_user`) is the single seam — swap it
for a Keycloak/Supabase JWT validator that returns the same
`TokenUser` (id/email/role/clinic_id) and nothing else changes.
Passwords would then live in the IdP; existing bcrypt hashes are
migrated by forcing a password reset, not by importing hashes.

## DV-3 — passlib rejected: bcrypt used directly

`passlib` was installed first, then removed: its bcrypt backend
reads `bcrypt.__about__`, which bcrypt >= 4.1 removed, so every
hash logs an `AttributeError` (hashing still works, but the noise
and the version coupling are unacceptable for a security path).
`bcrypt` (hashpw/gensalt/checkpw) is used directly, with an explicit
72-byte password limit (bcrypt silently truncates beyond 72 bytes).

## DV-4 — RLS design: owner bypass is intentional, not a hole

Postgres RLS is bypassed by the table owner/superuser *by design*.
So the deployment has two roles: provisioning (schema, RLS, seed
clinic, create-user, migration) runs as the owner; the API connects
as the restricted `receptionist_app` role, which owns nothing, so
RLS applies to it in full. Consequences, all deliberate:
- `clinics` and `users` have NO INSERT policy: creating a clinic or
  a user is an operator action (CLI/migration, as owner), never a
  tenant API action. There is no self-registration endpoint.
- Login must find a user *before* its clinic is known, so the
  lookup goes through the `SECURITY DEFINER` function
  `auth_get_user_by_email` (returns exactly one row by email);
  every other user read goes through the scoped policy.
- `audit_log` has SELECT/INSERT policies only — no UPDATE/DELETE —
  so append-only is enforced by the database, not just by code.
- Sessions set `app.current_clinic_id` with `SET LOCAL`
  (transaction-scoped), so a pooled connection can never leak one
  clinic's identity into the next checkout.
- Verified by test: as the restricted role, GUC unset sees zero
  rows; GUC=A sees only A's rows; cross-clinic INSERT is refused.

## DV-5 — No exclusion constraint: advisory lock instead

The double-booking race is closed with
`pg_advisory_xact_lock(hashtext('appt:<clinic_id>:<doctor>'))`
inside the booking transaction: writers for the same doctor
serialise, so the overlap check and the insert cannot race. An
exclusion constraint (`tstzrange` + `btree_gist`) was the first
choice, but the local Postgres (pgserver wheel) ships no contrib
extensions — `CREATE EXTENSION btree_gist` fails there — so the
constraint could not be *verified* here, and an unverified
migration is worse than a verified lock. The advisory lock is
sufficient on its own (verified by a 5-thread race test: exactly
one booking wins). If a future Postgres ships `btree_gist`, the
constraint can be added as belt-and-braces; the lock stays either
way. (Managed Postgres — RDS, Supabase, Neon — does ship
`btree_gist`, but that was not verified in this step.)

## DV-6 — Auth on API/dashboard routes is a deliberate breaking change

Step 1 requires every dashboard/API route to be authenticated, so
the pre-existing API tests (which called endpoints with no token)
had to change. They were updated to authenticate via the shared
`authed_client` helper — not weakened: the *same* behaviours are
still asserted, and `tests/test_auth.py` now asserts the new
behaviour explicitly (no token -> 401, forged/expired token -> 401,
wrong role -> 403). `/health` and the Twilio webhooks stay public
by design: `/health` carries no patient data, and Twilio cannot
present a JWT. Webhook signature verification is Step 2/4 work, not
Step 1.

## DV-7 — One rate limiter per app instance

`slowapi`'s `Limiter` was first a module singleton; its in-memory
storage then shared one bucket across every app in the process —
including every test client — and the suite hit 429s. Each
`create_app()` now builds its own limiter (`make_limiter()`), so
buckets are per-process-per-app. The key is per-clinic + per-IP
(see DV-13). Production upgrade (Step 5): Redis-backed storage;
limits and keys stay the same.

## DV-8 — SQLite fallback keeps the legacy Store; audit is Postgres-only

When `DATABASE_URL` is unset the app still runs on the SQLite
`Store` with zero setup (demo mode). Auth still works there: users
live in `auth.db` next to the clinic database. The audit trail,
RLS and multi-clinic scoping are Postgres-only — in SQLite mode a
login event goes to the application log instead, and a user whose
clinic is not id 1 gets 403 on data endpoints (there is only one
clinic in that mode). This is documented in the README, not hidden.

## DV-9 — API still validates against config.yaml, not per-clinic DB config

The `clinics` table stores per-clinic config (doctors, hours, fees,
timezone, Plivo references), but the API endpoints still validate
doctors/hours against the `config.yaml` clinic — the tenant's
DB-stored config is not yet consulted for validation. Per-clinic
validation (and a per-clinic settings UI) belongs to Step 3
(Next.js dashboard), when clinics are actually provisioned through
the product. The data model is ready; the enforcement point is not
yet switched over. Do not onboard a second clinic with different
doctors/hours until Step 3 lands.

## DV-10 — Weekend flake fix (legitimate fixture fix)

`test_reminders_lists_due` / `test_reminders_send_marks_sent` failed
on Sat 2026-11-14 because `next_working_day()` lands Monday ~46h
ahead, outside the 24h reminder lead. Fixed with
`slot_within_lead()` (now + 12h), which is inside the lead window
on any weekday. Reminder logic does not depend on working days (the
store books without a closed-day check), so the fixture change does
not weaken what the tests assert — it removes a time dependency.
Full suite went 175 passed / 2 failed -> 177 passed at baseline.

## DV-11 — Local Postgres via pgserver; no Docker/apt on this VM

No `psql`/`postgres`/`docker` binaries and no usable apt cache on
this VM. Real Postgres 16.2 was obtained from the pip-installable
`pgserver` wheel. Two quirks, both fixed locally and documented in
`scripts/local_postgres.sh`: Postgres refuses to run as root (the
server runs as the unprivileged `pgserver` user), and the wheel's
bundled-libs directory was group-only readable (fixed with
`chmod o+rX`). `docker-compose.yml` is a deployment artifact for
the VPS and was NOT run here — validate it on the VPS with
`docker compose up -d`.

## DV-12 — Migration call-log dedup (found during verification)

The first migration re-run duplicated call logs (appointments were
already deduped, call logs have no natural key). Fixed by
preserving the original SQLite `created_at` on insert (new optional
`PostgresStore.log_call(..., created_at=...)`) and deduping on
(caller_phone, outcome, created_at). Re-runs are now fully
idempotent: second run moves 0 rows and exits 0. The migration test
asserts this.

## DV-13 — Rate-limit key reads the token unverified (bucket only)

The slowapi key function reads `clinic_id` from the Bearer token
with `jwt.get_unverified_claims` purely to pick a bucket. It is
never trusted for auth (the auth dependency still verifies the
signature), and the IP is always part of the key, so a forged token
can only pollute its own IP's bucket. Anonymous callers are keyed
by IP alone.

## DV-14 — No self-registration endpoint

Accounts are created only by the operator
(`python -m receptionist.cli create-user`). A clinic SaaS must not
let strangers create tenant accounts; an invite flow (owner invites
a receptionist) is Step 3 work.

## DV-15 — JWT secret: ephemeral fallback, never hardcoded

`JWT_SECRET` comes from the environment. When unset, the app
generates a random per-process secret and logs a warning — logins
work, but tokens die on restart. Production must set `JWT_SECRET`;
there is no default secret anywhere in code or git.

## DV-16 — Pipecat pipeline: the Receptionist stays the brain

`receptionist/voice_pipeline.py` wires STT -> `ReceptionistProcessor`
-> TTS. The deterministic `conversation.py` state machine is the
brain: no Pipecat LLM service is used as the brain, because the
booking rules (doctors, hours, double-booking lock) already live in
the state machine and the booking service, and an LLM must never be
able to invent a booking. Pipecat's LLM services (Google/Ollama) are
only used as the *intent classifier* inside `adapters.py` — and the
stub classifier is the fallback. VAD/interruption are Pipecat
defaults (barge-in on). The `PlivoFrameSerializer` is NOT a pipeline
processor in Pipecat 1.16 — it is set up by the transport, so the
`PlivoMediaSession` sets it up itself with a real SystemClock, a
real TaskManager and the pipeline task (which IS the PipelineWorker);
its `setup()` only reads the sample rates, but the fields are
required. Two Pipecat gotchas, both now tested: (1) a `PipelineRunner`
defaults to `handle_sigint=True`, and `loop.add_signal_handler`
raises in any non-main thread — under uvicorn/TestClient the runner
died silently (the exception was swallowed by `gather`), so every
runner here is built with `handle_sigint=False` and gather results
are inspected; (2) a `FrameProcessor` belongs to one pipeline run —
reusing processors across runs hangs the suite.

## DV-17 — Sarvam-vs-Deepgram bench: harness only, NO verdict

`scripts/stt_bench.py` + `scripts/stt_fixtures.py` (50 Hindi/Hinglish
booking utterances: names, dates, doctors, symptoms, code-switching)
score WER + latency + cost and print a comparison table. It runs
today against stub/fake adapters (stub WER 0.0000, FakeNoisyStt
0.1183) to prove the harness works. It must NOT be quoted as a
Sarvam-vs-Deepgram verdict: mock audio (fixture text as bytes) is
not speech, and both real providers are NOT CONFIGURED without keys.
The live comparison is pending Khushi's laptop/keys and real audio
recordings (`--audio-dir` with `<id>.wav` files).

## DV-18 — MCP design: server yes, client no

`receptionist/mcp_server.py` exposes 7 tools (`list_free_slots`,
`book_appointment`, `reschedule_appointment`, `cancel_appointment`,
`list_appointments`, `send_reminder`, `get_clinic_info`) via the
open-source Python `mcp` SDK v2 (`MCPServer`). Tools reuse
`booking_service` + the store/auth layers — no duplicated booking
logic — and enforce the same tenant scoping (Postgres `for_clinic`,
RLS as second line of defence; SQLite refuses non-clinic-1 users
rather than serving the wrong clinic's data) and the same audit
(`mcp:<email>` actor). Auth: stdio mode takes one operator JWT
(`--token` / `MCP_TOKEN`, validated once at startup, single-tenant);
HTTP mode (`--http`, streamable HTTP on 127.0.0.1:8001) authenticates
every call with its own Bearer <redacted> `--token` is refused
with `--http`. Where MCP does NOT fit: the voice pipeline is NOT an
MCP client — the Receptionist is the tool-caller and the booking
rules live in-process; Pipecat's `mcp_service` was evaluated and not
wired (it would add a network hop and a second source of truth for
the same tools). No vendor MCP client hook exists: Plivo, Sarvam,
Deepgram and Gemini all expose REST APIs, not MCP servers — there
is nothing to connect a client to.

## DV-19 — Plivo webhook signature V3

`receptionist/plivo.py` verifies `X-Plivo-Signature-V3` (and the
main-account `X-Plivo-Signature-Ma-V3` fallback) per Plivo's docs:
canonical string = full URL + POST params sorted case-sensitively,
each `name+value` concatenated, + the `X-Plivo-Signature-V3-Nonce`;
HMAC-SHA256 with the (sub)account Auth Token, Base64, compared with
`hmac.compare_digest`. A missing nonce, a tampered param or a forged
signature is a 403 when a token is configured. With no token the
endpoint accepts and logs a warning (dev/demo mode only — a
production deploy must set `PLIVO_AUTH_TOKEN`). Header lookup is
lowercase because Starlette headers are case-insensitive.

## DV-20 — Gemini model ID pin

`gemini-2.5-flash-lite` is pinned in config. Pipecat 1.16's own
default is `gemini-3.6-flash` — a different (newer) model id — so
the pin is deliberate and the comment in `config.py` says to re-check
the ID at deploy time. No live Gemini call was made (no key); the
adapter is verified with a fake genai client only.

## DV-21 — Ollama default model is now Qwen 14B

`llm.ollama_model` default changed `llama3.1` -> `qwen2.5:14b`
(research report §5: Qwen 14B is the configured local fallback).
`llama3.1` is still selectable via config.yaml / `OLLAMA_MODEL`.
The shipped `config.yaml` still defaults `llm.provider` to `stub`
(zero keys -> demo works); production sets `LLM_PROVIDER=gemini`
and the chain is Gemini -> Ollama Qwen -> StubLlm.

## DV-22 — Kokoro-82M verified on CPU on this VM

`kokoro-onnx==0.6.1` synthesised a real short phrase to 24 kHz PCM
on this CPU-only VM (model files auto-downloaded once to
`~/.cache/pipecat/kokoro-onnx/`). It is the open-source TTS fallback
(`tts_provider: kokoro`); if the package is missing or the download
fails, the adapter raises `NotConfiguredError` and the factory falls
back to the stub — never a crash mid-call.

## DV-23 — Postgres re-provisioned after the VM replacement

The VM was replaced mid-Step-2: the `pgserver` user and the
`/tmp/pgtest4` data directory vanished. The user was recreated,
the DV-11 wheel-permission fix re-applied, plus `chmod o+rx
/home/hatch` (the home dir blocked traversal), and Postgres 16.2
was restarted with data in the repo-local `.pgdata/` (persistent,
gitignored) instead of `/tmp`. Full suite re-verified after the
restart. Lesson: anything in `/tmp` is volatile across VM
replacements; durable state belongs in the workspace.

## DV-24 — Health endpoint keeps the legacy `ollama` key

`/health` reports the LLM chain (`llm_chain`) plus `voice_stt`,
`voice_tts` and `plivo_configured`, but keeps the old `ollama` key
(an existing test asserts `health["ollama"]["reachable"]`) — the
value is extracted from the chain's Ollama step, not a second probe.

## DV-25 — Pipecat service SDKs needed beyond pipecat-ai

`pipecat-ai[plivo]` alone does not run the Sarvam/Deepgram/Google
services: Sarvam STT needs the `sarvamai` SDK, Deepgram STT needs
`deepgram-sdk`, Google LLM needs `google-api-core`. All three are
pinned in `requirements.txt`. Environment quirk found on this VM:
the `sarvamai` SDK's httpx client fails to construct while the
sandbox proxy env vars are set (`httpx.InvalidURL` on the proxy
config) — the Pipecat factories catch that and fall back to the
stub; on the VPS those vars are not set. The REST adapters in
`adapters.py` use plain httpx and are unaffected.

## DV-26 — Booking validation is now shared (booking_service)

The API's doctor/time checks and the MCP tools both delegate to
`receptionist/booking_service.py` (one implementation, one set of
messages). The Plivo voice path uses the same service through the
Receptionist. `conversation.py` is still untouched; one known gap
remains there: its `call_started` log line still logs the raw caller
phone (Step 1 masking gap) — fixing it would touch the file, so it
is deferred, not silently fixed.

## What Step 2 inherits

- `DATABASE_URL` selects the backend; `PostgresStore` is the store
  interface Step 2's voice pipeline writes through (same methods as
  the SQLite store, so `Receptionist` is unchanged).
- Auth seam: `receptionist.auth.get_current_user` -> `TokenUser`;
  Plivo webhooks are signature-verified (DV-19) and rate-limited.
- Per-tenant telephony references live on `clinics`
  (`plivo_number`, `plivo_auth_id_ref`, `plivo_auth_token_ref`) —
  Step 2 reads them; secrets stay in env/vault, never in the DB.
- RLS + the restricted role are ready; Step 3 must connect the
  voice worker as the restricted role too, never as the owner.
- Known gaps for later steps: DV-9 (per-clinic API validation),
  DV-5 (optional exclusion constraint), Redis-backed rate limits,
  Razorpay/WhatsApp (Step 4).

## What Step 3 inherits (Step 2 done, 2026-11-14)

- Voice pipeline: `receptionist/voice_pipeline.py` (Pipecat, headless
  testable), Plivo webhooks + media stream (`/plivo/answer`,
  `/plivo/hangup`, `/plivo/stream`), Twilio kept as fallback.
- Adapters: Sarvam Saaras/Bulbul, Deepgram Nova-3, Kokoro-82M,
  Gemini Flash-Lite, Ollama Qwen 14B default; chain Gemini ->
  Ollama -> Stub; everything falls back to stubs with zero keys.
- MCP server: `receptionist/mcp_server.py` (7 tools, stdio + HTTP),
  not mounted in FastAPI — mounting it is Step 3 work if wanted.
- STT bench harness runs on mock audio only; the live Sarvam-vs-
  Deepgram verdict needs real keys + real audio (DV-17).
- Still untested live: a real Plivo call, real Sarvam/Deepgram/
  Gemini (no keys exist), real audio latency, Pipecat on the VPS.
  `docker-compose.yml` is still unrun (no Docker on this VM).
- `conversation.py` `call_started` still logs the raw caller phone
  (DV-26) — the file was left untouched per the Step 2 brief.

## Step 3 decisions (Next.js dashboard + landing, DV-9 fix, MCP mount)

## DV-27 — MCP mounted in FastAPI at /mcp (one process, not two)

The MCP server is mounted under the FastAPI app at `/mcp`
(streamable HTTP) instead of running as a separate process on
port 8001. Reasons: one process to operate (dashboard + MCP share
one store, one auth layer, one deploy), no second port to expose
or supervise, and the tools already authenticate per call with
the caller's own Bearer JWT, so sharing the process adds no new
trust. Two gotchas, both now handled and tested:
- The SDK's streamable-HTTP app only works with its lifespan
  running (its session manager starts there), and Starlette does
  not run a mounted app's lifespan — so `create_app()` enters the
  MCP app's lifespan from the FastAPI lifespan explicitly. Without
  this the mount answers 500 ("Task group is not initialized").
- The SDK's DNS-rebinding check validates the Host header against
  a fixed allow-list; the mounted app serves whatever public host
  FastAPI is deployed behind, so that check is disabled on the
  mount only. It is not the auth layer — every tool call still
  requires a valid Bearer JWT — and the standalone server
  (`python -m receptionist.mcp_server --http`) keeps the SDK
  default. `/mcp` redirects to `/mcp/` (mount trailing slash);
  clients should use `/mcp/` or follow redirects.
The standalone stdio + HTTP modes are unchanged and still work.

## DV-28 — Dashboard sessions are httpOnly cookies, never tokens in JS

Login goes through Next.js route handlers (`/api/auth/login`,
`/api/auth/refresh`, `/api/auth/logout`) that proxy to FastAPI
and set the access token (15 min) and refresh token (7 days) as
httpOnly, SameSite=Lax cookies; the refresh cookie is scoped to
`/api/auth/refresh` so it is not sent on every API call. All
dashboard API calls go through the same-origin proxy
(`/api/backend/[...path]`), which attaches the Bearer token
server-side and refreshes once on a 401 before retrying. The
access token is never in localStorage, never in JavaScript, and
therefore never visible to a third-party script. Trade-off vs
storing the token in JS: the dashboard cannot call FastAPI
directly from the browser (it must go through Next.js), and the
refresh cookie's narrow path means the browser client refreshes
via the route handler rather than holding the token itself —
both accepted deliberately. The legacy plain-HTML dashboard at
`GET /` is untouched (it still needs a Bearer token in the
request); the Next.js dashboard is the product dashboard now.

## DV-29 — DV-9 fixed: validation reads the tenant's DB config

Booking validation (doctor list, working days/hours, slot
length, timezone) now uses the requesting clinic's stored config
(`PostgresStore.get_clinic_config`), with `config.yaml` only as
the seed for the default clinic and the fallback on the SQLite
path. The same rule applies everywhere a booking is made: the
HTTP API, the MCP tools, and the voice paths (Twilio + Plivo —
the Receptionist for a call now gets the dialled clinic's
config). The scoped store's timezone is set to the tenant's
timezone per request, so UTC conversions at the DB boundary use
the tenant's zone. `GET/PATCH /api/clinic/settings` (owner-only
writes) is the API for that config; a PATCH re-validates the
merged config as a whole (bad timezone, end-before-start, empty
doctor list are all rejected and change nothing) and writes an
audit row. `PATCH/DELETE /api/appointments/{id}` (reschedule /
cancel) were added because the dashboard needs them; there was
no reschedule/cancel API endpoint before Step 3. Existing tests
were not weakened: the API validation tests still assert the
same behaviours on the SQLite path (config.yaml clinic), and the
new tests prove clinic B (different doctors/hours/days) is
enforced independently of clinic A and of config.yaml.

## DV-30 — Subscription status is shown honestly as "not configured"

The settings payload carries `subscription_active` (the stored
boolean) and `subscription_status` (`"active"` /
`"not_configured"`). The dashboard shows "Billing not
configured" until Step 4 wires Razorpay — it never claims a paid
status. The landing page prices (₹5,000/month + ₹15,000
one-time setup) are presented as the current offer, not a
promise; the footer says the setup call confirms the final price.

## DV-31 — shadcn/ui components are vendored copy-paste, not CLI output

The dashboard uses shadcn-style components (Button, Card,
Badge, Input, Dialog, Table) written as copy-paste source in
`frontend/src/components/ui/` — which is how shadcn/ui works
(you own the code). They were written by hand rather than
generated by the shadcn CLI so the scaffold does not depend on
the CLI's network template at build time. `class-variance-authority`,
`clsx`, `tailwind-merge` and `@radix-ui/react-slot` (for
`asChild`) are real dependencies, pinned in `package.json`.

## DV-32 — No invented customer logos or testimonials on the landing

The research report asks for a logos section; the landing has
none, deliberately. No clinic has used the product yet, so any
named clinic logo or testimonial would be invented. The page
uses honest copy ("Built for small clinics in India") and real
numbers (price, hours, double-booking guarantee) instead. Add
real logos only when real clinics agree to be named.

## DV-33 — System font stack, no Google Fonts fetch at build

`create-next-app` ships Geist via `next/font/google`, which
downloads font files at build time. The layout uses a system
font stack instead, so `npm run build` never depends on a font
CDN being reachable — a deploy on a network-restricted machine
still builds. The typeface is plainer than Geist; that is the
accepted trade-off for a build that cannot fail on fonts.

## DV-34 — Next.js upgraded at scaffold time for a security fix

`create-next-app@15.5.7` installed Next 15.5.7, and npm warned
it has a security vulnerability (see the Next.js security update
of 2025-12-11). Next, React and eslint-config-next were upgraded
to 15.5.29 / 19.2.3 at scaffold time, before any app code was
written. All frontend versions are pinned exactly in
`frontend/package.json` (`--save-exact`).

## DV-35 — No headless browser on this VM: UI smoke is curl-level

No Chromium, Playwright or Puppeteer exists on this VM, so the
E2E smoke test is scripted curl against the production build +
the real FastAPI app on local Postgres (login through the Next.js
route handler, list/book/reschedule/cancel/settings/audit through
the proxy, refresh with the refresh cookie only). It proves the
wiring end to end, but it does not prove the pages render
correctly in a real browser: hydration, the appointments table
rendering real data, and the dialogs' behaviour in a browser are
still untested live. Verify those in a real browser before
showing the dashboard to a clinic.

## Step 4 decisions (Razorpay + WhatsApp reminders, DV-36…)

## DV-36 — Razorpay: official SDK, injectable client

The official `razorpay` Python SDK (2.0.1) installed cleanly from
pip, so it is used instead of hand-rolled REST over httpx: it wraps
the same calls (plan create, subscription create, webhook signature
check) and is the best-documented path. `RazorpayClient` takes an
injectable client (`_client`) so tests use a fake and never touch
Razorpay's network; the pure signature check
(`verify_webhook_signature`, hex HMAC-SHA256 of the raw body) is
implemented in `billing.py` rather than delegated to the SDK, so
the endpoint never depends on SDK internals. If the SDK ever
becomes unavailable, the same REST calls can be made over httpx —
the wrapper is the only place that knows about the SDK.

## DV-37 — Dunning grace window: 7 days

A failed payment moves the clinic to `past_due` with
`grace_until = now + 7 days`; inside the window the service keeps
running, past it the service paths refuse. 7 days is a product
choice, not a Razorpay rule: long enough for a clinic to fix a
failed UPI mandate, short enough that a non-paying clinic is not
served indefinitely. It is a named constant (`GRACE_DAYS` in
`billing.py`, surfaced on `GET /api/billing`) so Step 5 can tune
it without hunting through code.

## DV-38 — Setup fee is a separate one-time charge, not in the plan

The offer is ₹5,000/month + ₹15,000 one-time setup (pricing A).
The Razorpay plan is the ₹5,000/month recurring subscription only
(`total_count=120`, i.e. 10 years — effectively until cancelled);
the ₹15,000 setup fee is collected at onboarding as a separate
one-time charge (Razorpay Payment Link / invoice), not folded into
the plan. Folding it in would either overcharge month one every
time the plan is recreated or need a first-cycle-only hack; a
separate charge is what Razorpay's own onboarding flow expects.
The setup fee is recorded in the plan constants and on the billing
page so the offer is never misquoted.

## DV-39 — Subscription state: stored status + active mirror, webhook-only writes

`clinics` carries `subscription_status` (the source of truth:
`not_configured` / `created` / `active` / `past_due` /
`cancelled` / `expired`) plus `subscription_active` (a boolean
mirror of "active", for the dashboard's quick check),
`subscription_id`, `razorpay_customer_id`, `current_period_end`,
`past_due_since`, `grace_until`. Only verified Razorpay webhooks
(`billing.apply_webhook_event`) and the subscribe flow recording
the subscription Razorpay itself created may write them. The
settings API cannot: `ClinicSettingsIn` has no subscription
fields, and `update_clinic_config` defensively strips them if a
future caller passes them. A PATCH carrying only subscription
fields is a 422 that changes nothing — verified by test.

## DV-40 — Gating scope: what is refused, and what is not

Gated (402 / spoken refusal / MCP tool error) when
`BILLING_ENFORCED=true` and the clinic is not `active` (or
`past_due` inside grace): booking via API, rescheduling via API,
incoming voice calls (Twilio + Plivo — the caller hears the
refusal, no Gather, no media stream), and the mutating MCP tools
(book / reschedule / cancel / send_reminder). NOT gated: cancelling
(a cancellation frees a slot — refusing it would punish the
patient), any read (appointments, calls, settings, audit, billing
itself), and the login flow. Demo mode (`BILLING_ENFORCED=false`,
the default) never gates — that is what keeps the scripted demo
working with zero keys.

## DV-41 — WhatsApp: one sender per install (Step 4 limit)

The WhatsApp phone_number_id / access token come from the
environment — one WhatsApp Business number for the whole install.
Per-clinic senders (a number per clinic, like the per-clinic Plivo
numbers) are a Step 5 item. Consequence, documented not hidden:
the WhatsApp webhook attributes delivery statuses and STOP replies
to the default clinic, because a webhook carries no clinic id.
Opt-ins themselves are per-clinic (the `whatsapp_optins` table is
keyed by clinic + phone), so the send path is correctly scoped —
only the inbound webhook attribution is install-wide.

## DV-42 — WhatsApp template, opt-in default-off, SMS fallback order

One template, utility category: `appointment_reminder`
(`Hello {{1}}…` — full text in `receptionist/whatsapp.py`,
parameters patient / clinic / doctor / date-time in that order).
Sending uses the template name + language + parameters, never a
free-form body. Opt-in defaults to *off*: no row in
`whatsapp_optins` means not opted in, and the dispatcher never
messages WhatsApp without a row saying so. Opt-out is immediate
(STOP / UNSUBSCRIBE / OPT OUT replies flip the flag via the
webhook; booking with `whatsapp_opt_in=true` sets it). Dispatch
order is WhatsApp (configured + opted in) → SMS (existing Twilio
sender) → failed (both down: not marked sent, retried next run).
MSG91 is a documented future SMS option only — no third sender
was built untested. The SMS stub still backs the offline demo.

## DV-43 — Alembic 0001 broke when POSTGRES_DDL grew (fixed by splitting it)

Extending the shared `POSTGRES_DDL` with the new tables' RLS
broke migration 0001: it runs the DDL before `billing_events` /
`whatsapp_optins` exist (`relation "billing_events" does not
exist`), failing `test_alembic_upgrade_head_creates_schema`. The
DDL is now split: `POSTGRES_DDL` (base tables, run by 0001) and
`POSTGRES_DDL_STEP4` (new tables, run by 0002);
`apply_postgres_ddl` runs both after `create_all`, so code and
migration cannot drift. Lesson: the shared DDL string is not one
migration's DDL — it is the *current* schema's DDL, and a new
migration must only run the part whose tables it just created.

## DV-44 — ensure_schema backfills Step 4 columns on Step 3 databases

`create_all` does not add columns to tables that already exist,
so an app pointed at a Step 3 Postgres would crash selecting the
new subscription columns. `PostgresStore.ensure_schema` now runs
idempotent `ADD COLUMN IF NOT EXISTS` for the six new clinic
columns (the same columns migration 0002 adds). Alembic remains
canonical for production deploys; this is the first-run / local
path catching up a database that predates the migration.

## DV-45 — Voice opt-in deferred (conversation.py untouched)

The brief says patients opt in "via the booking flow/voice". The
booking-flow half is built (`whatsapp_opt_in` on the booking API).
The voice half is not: capturing opt-in mid-call would mean
touching `receptionist/conversation.py`, which stays untouched
per the standing rule (its `call_started` raw-phone log line is
still the known gap, DV-26). A patient who books by phone is
therefore not WhatsApp-opted-in until they opt in at booking time
through the dashboard/API or by replying to an SMS reminder.
Step 5 can add a voice opt-in turn when the file is next opened
deliberately.

## DV-46 — SQLite opt-ins are in-memory only

The SQLite fallback has no opt-ins table, so `Store` keeps them in
an in-memory dict: an opt-in set in one process does not survive
a restart or reach another process (the CLI opens its own store).
That is demo-only behaviour, documented in `db.py`; Postgres is
the durable store. It also means the WhatsApp channel of the
reminders CLI is only demonstrable on Postgres — the CLI test for
it runs on Postgres for exactly that reason.

## DV-47 — Billing/WhatsApp webhooks fail closed, even in demo mode

Unlike Plivo (DV-19: unverified webhooks accepted with a warning
when no token is configured, dev/demo only), the Razorpay and
WhatsApp webhooks refuse everything when their secret is unset
(503) and refuse unsigned/forged bodies (401). A billing event
that cannot be authenticated must never flip a clinic's paid
status — not even locally. The subscribe endpoint is the same:
no keys → honest 503, never a fake checkout.

## DV-48 — DLT / compliance notes (Step 5 formalises)

Step 4 builds no non-compliant path, but does not complete the
registration: outbound reminder traffic in India needs
DLT-registered templates/headers (TRAI TCCCPR 2018) for SMS, and
Meta template approval + opt-in for WhatsApp; reminders are 1:1
appointment reminders only, rate-limited per clinic (the existing
API rate limits apply; no bulk/blast endpoint exists). The README
"Compliance (DLT / WhatsApp)" section lists exactly what is still
to be registered before any patient is messaged. The Plivo
reseller rule (DV-13 in the decision file) is unchanged: each
clinic needs its own approved application/number.

## DV-49 — Billing history is the stored webhook events

There is no separate invoice store in Step 4: `GET /api/billing`
returns the clinic's `billing_events` rows (event type,
subscription, time) as the payment/invoice history. GST invoices
live in the Razorpay dashboard (research report §6). If Step 5
needs line-item invoices in-product, it can build them from these
rows — the raw payloads are stored verbatim for exactly that.

## DV-50 — WhatsApp 24-hour window: documented, not gated

A reminder is a business-initiated utility template message, so it
is sent (and charged at the utility rate, ₹0.115/msg + GST)
regardless of the 24-hour customer-service window. The window
governs *replies* (a patient writing back starts a service
conversation), not template sends — so the dispatcher does not
check it. This is documented in `whatsapp.py` because it is the
easiest thing to get wrong when a reply path is added later.

## What Step 5 inherits (Step 4 done, 2026-11-14)

- Billing: `receptionist/billing.py` (Razorpay SDK 2.0.1, plan
  ₹5,000/mo + ₹15,000 setup, 7-day grace, webhook-only state,
  idempotent on event id), `POST /razorpay/webhook` (HMAC verified,
  fail-closed), `GET /api/billing` + `POST /api/billing/subscribe`
  (owner only), gating on booking/reschedule/voice/MCP (402 /
  spoken refusal / tool error), demo mode ungated by default
  (`BILLING_ENFORCED=false`). Migration 0002 + RLS for
  `billing_events` / `whatsapp_optins`.
- WhatsApp: `receptionist/whatsapp.py` (Meta Cloud API, template
  `appointment_reminder`, opt-in table, STOP handling, delivery
  statuses to the audit log), `POST /whatsapp/webhook` (+ GET
  verification handshake), dispatcher WhatsApp → Twilio SMS →
  failed, reminders CLI reports the channel per reminder
  (`[whatsapp]` / `[sms]`).
- Frontend: `/dashboard/billing` (owner only) + expanded
  overview subscription card (status, next billing date, grace
  note, link to billing); `BillingCard` component + 5 tests.
- Still untested live: a real Razorpay account / plan / webhook /
  payment (none exist), real WhatsApp Business API + template
  approval + real delivery, real SMS/WhatsApp delivery to a
  patient, production deploy. Also open: per-clinic WhatsApp
  senders (DV-41), voice opt-in (DV-45), DLT registration (DV-48),
  real-browser dashboard check (DV-35).
- Version: 0.6.0.

## Step 5 decisions (Hardening: DLT, monitoring, backups, load test, security audit — DV-51…)

## DV-51 — DLT sending window: configurable guard, default OFF

The 09:00–21:00 window binds promotional traffic; appointment
reminders are 1:1 transactional/service traffic, so the correct
default per the research report §4 is *not* to enforce it
(`ComplianceConfig.enforce_sending_window=False`). A clinic can
turn it on (`DLT_ENFORCE_SENDING_WINDOW=true`) for a conservative
policy. When enforced, an out-of-window reminder is deferred
(channel `deferred`, audit `reminder_deferred_window`, never
marked sent) and retried by the next run. The window is
09:00–21:00 IST by default (`DLT_WINDOW_START/END`, tz
Asia/Kolkata); naive datetimes are read as IST, never
server-local. The blocklist and template registry are always
enforced, whatever the window flag says.

## DV-52 — Template registry fails closed on Postgres, demo-open on SQLite

On Postgres a WhatsApp template sends only when its registry row
says `approved` — no row, pending or rejected all fall back to
SMS, and the template is never attempted. On the SQLite fallback
there is no durable registry, so only the built-in
`appointment_reminder` counts as approved (DV-55). One existing
test (`test_whatsapp_dispatch_audit_row_on_postgres`) was updated
to approve the template first — a new precondition's setup, not a
weakening: it now exercises the registry it previously bypassed.

## DV-53 — DND/blocklist is a refusal, not a fallback

A blocked number is never messaged on any channel — not WhatsApp
*and* not SMS. The dispatcher returns channel `blocked`
(audit `reminder_blocked_dnd`) and does not mark the reminder
sent, so the operator sees the block in the audit trail instead
of the reminder silently going out on the fallback channel. The
blocklist is never auto-purged (retention: infinite).

## DV-54 — Metrics are labels-only: no PII in Prometheus or Sentry

`/metrics` carries counters/histograms with method/route/status/
provider/channel/outcome labels only — no phones, names or clinic
names (tested: a booking's phone never appears in the scrape).
Sentry's `before_send` (`receptionist/sentry.py::scrub_event`)
masks every 10+-digit run and drops request bodies, headers and
token/user-PII fields. Sentry is env-gated (no DSN = disabled,
never a crash) and `send_default_pii=False`.

## DV-55 — SQLite demo mode stays demo mode for compliance

Blocklist + template registry are in-memory on the SQLite
fallback (same treatment as the Step 4 opt-ins, DV-46): they do
not survive a restart. Production reminders run on Postgres.
This is documented in `docs/compliance-dlt.md`, not hidden.

## DV-56 — pip-audit findings: accepted risks, no fix exists

`pip-audit -r requirements.txt` (2026-11-14): 102 deps, 3
findings in 2 packages, both at their latest released versions
with no fix version published — python-jose 3.5.0
(PYSEC-2026-4298, HMAC init accepts DER public keys) and ecdsa
0.19.2 (PYSEC-2026-1325 ×2, Minerva timing on P-256
sign_digest). Neither is exploitable here: the app uses HS256
with a symmetric secret only (algorithm pinned on decode) and
never calls ECDSA signing. Recorded as accepted risks in
SECURITY.md with the re-check rule (re-run pip-audit on every
dependency change; upgrade the moment a fix lands). `npm audit`
could not run on this VM: the sandbox registry policy denies the
audit endpoint (403 policy_denied) — frontend deps are
exact-pinned and Next was already upgraded for its known vuln in
Step 3 (DV-34); run `npm audit` on the operator's machine before
release.

## DV-57 — Load tests run against a live uvicorn server, not TestClient

Fifty TestClients sharing one app deadlocked on the test portal
(the first load-test attempt hung with ~0 CPU). The HTTP load
tests now start a real uvicorn subprocess per test and drive it
with httpx. Two environment quirks, both fixed in the tests and
documented: (1) this sandbox's NO_PROXY contains bracketed IPv6
entries (`[::1]`) that httpx cannot parse (InvalidURL) — test
clients use `trust_env=False` and the server env strips proxy
vars (same family as the DV-25 sarvamai proxy issue; the VPS has
no proxy vars); (2) Locust (`scripts/locustfile.py` +
`scripts/load_test.sh`) is the operator's repeatable load runner
for the same scenarios.

## DV-58 — Retention policy is policy only; no purge job yet

`compliance.RETENTION_DAYS` defines the DPDP-conscious periods
(transcripts/recordings 90d, reminder audit + audit log 1y,
billing events 8y, blocklist never). No purge job deletes
anything in Step 5 — the operator must schedule one before real
patient traffic (see `docs/compliance-dlt.md` §6 checklist).

## DV-59 — Redis-backed rate limits: still not built

DV-7/DV-13 deferred Redis-backed limits to Step 5. The in-memory
per-app limiter stays: the product is a single-process deploy
(one uvicorn worker), so per-process buckets are correct for the
pilot, and the per-clinic keying (the part that stops one clinic
starving another) is load-tested. Redis backing becomes required
only when the API runs multi-process/multi-host — recorded here
so it is not silently forgotten.

## DV-60 — Voice opt-in (DV-45) still deferred

Step 5 opened `conversation.py` for the DV-26 masking fix, but
adding a mid-call WhatsApp opt-in turn would change the booking
flow (the DONE transition after confirmation) and its tests, for
a feature no clinic has asked to prioritise over hardening. It
stays open: a patient who books by phone is not WhatsApp-opted-in
until they opt in via the dashboard/API or by replying to an SMS
reminder. Per-clinic WhatsApp senders (DV-41) also stay open —
one sender per install, webhook attribution to the default clinic.

## DV-61 — /metrics is public by necessity, restricted by proxy

Prometheus scrapes without a login, so `/metrics` has no auth —
exactly like `/health`. In production Caddy must restrict it to
the monitoring network (localhost / Docker network). This is
stated in the endpoint's docstring, in SECURITY.md and in the
monitoring docs; it is not an oversight.

## DV-62 — DV-35 real-browser check: attempted, still open

Three attempts on this VM, all documented so the next agent does
not repeat them:
1. `playwright install chromium --with-deps` — stuck on
   `apt-get update` (no usable apt cache on this VM, as in
   earlier steps) and was killed.
2. Direct CDN download of the Chromium build (revision 1255, from
   the Playwright driver manifest) via curl — HTTP 400 from both
   `cdn.playwright.dev` and `playwright.azureedge.net` URL forms.
3. Plain `playwright install chromium` — reached a
   user-confirmation gate the subagent cannot clear (the download
   needs an approval the parent agent / user must give).
Playwright 1.65.2 IS installed in `.venv` now, so a future run
only needs the browser binary: approve the download (or run the
install from a browser-capable agent), then drive the dashboard
in a real Chromium and record screenshots. The dashboard is still
only curl-verified (DV-35 stands) — do not show it to a clinic
on the strength of the curl smoke test alone.

## DV-63 — SQLite demo-open template default was documented but not implemented (found by the final regression)

The first full-suite run of Step 5 failed 3 WhatsApp tests
(`test_dispatch_whatsapp_when_opted_in`,
`test_detailed_send_reports_channel_per_reminder`,
`test_cli_reminders_send_reports_channel`). Root cause: DV-52/DV-55
documented that the SQLite demo store treats the built-in
`appointment_reminder` template as approved without registration
(the module docstring of `compliance.py` and
`test_unapproved_template_never_sent_falls_back_to_sms` both say
so), but `db.py get_template_status` returned `None` for an
unregistered template, so `is_template_approved` returned False
and every WhatsApp dispatch fell back to SMS. Fix (code, not
test): `db.py get_template_status` now returns `"approved"` for
the built-in template when it was never registered in this
process; any other name still needs an explicit approval, and an
explicit `rejected` registration still wins. Postgres is
unchanged and stays fail-closed — no row means not approved.
One of the three failures was the Postgres CLI test, which
needed the new precondition instead (it now registers the
template approved first, the same pattern as the earlier
`test_whatsapp_dispatch_audit_row_on_postgres` fix — a setup
addition, not a weakening). New regression test:
`test_builtin_template_approved_by_default_on_sqlite_demo`.
This is exactly why the final regression exists: the Step 5
suites passed in isolation, the full suite caught the interaction.

## What Step 5 delivers (2026-11-14)

- DLT/compliance: `receptionist/compliance.py` (window, blocklist,
  template registry, retention policy), `dnd_blocklist` +
  `message_templates` tables + RLS (migration 0003), dispatcher
  gates, `docs/compliance-dlt.md`.
- Monitoring: `receptionist/metrics.py` (GET /metrics, HTTP/
  booking/call/webhook/reminder counters, STT/TTS/LLM histograms,
  DB pool gauge), `receptionist/sentry.py` (env-gated, PII
  scrubbed), Grafana dashboard + Prometheus alerts + Uptime Kuma
  monitors under `monitoring/`, all three services in
  `docker-compose.yml`.
- Backups: `scripts/backup.sh` (pg_dump -Fc + manifest with row
  counts + SHA-256, 30-day pruning) + `scripts/restore_verify.sh`
  (throwaway-DB restore, PASS/FAIL) + `scripts/backup.env.example`
  (WAL archiving + S3-compatible India-region template).
- Load test: `scripts/locustfile.py` + `scripts/load_test.sh`
  (Locust) and `tests/test_step5_load.py` (live-server race /
  sustained / rate-limit isolation / 5-way voice concurrency);
  numbers in `docs/load-test.md`.
- Security: `SECURITY.md` (threat model, controls, audit results,
  residual risks), security headers + CORS tightening in the app,
  exact dependency pinning everywhere, pip-audit + gitleaks
  evidence, `tests/test_step5_security.py`.
- DV-26 fixed: `conversation.py` `call_started`/`call_finished`
  log masked phones only, with a test.
- Version: 1.0.0 (full regression green — see the Step 5 report).
