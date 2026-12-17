# Security policy (Step 5)

**Nothing here claims the system cannot be hacked.** It cannot be
— no system can. This document states the threat model, the
controls actually built, how to report a vulnerability, and the
residual risks that remain. Read it before deploying.

## Threat model

Who might attack this system, and what they want:

| Attacker | Goal | Most likely path |
|---|---|---|
| Opportunistic internet scanner | Find an open API / steal data | Unauthenticated endpoints, known CVEs in old deps, exposed `/metrics` or Postgres |
| A clinic's own curious user | See another clinic's patients | Cross-tenant API calls, token reuse, IDOR on appointment ids |
| A malicious caller | Book fake appointments / spam reminders | Voice path with no auth, webhook forgery, reminder abuse |
| A phisher / impersonator | Send fake reminders as the clinic | Forged Plivo/Razorpay/Meta webhooks, SMS spoofing |
| A compromised dependency | Run code in the deploy | Supply-chain: unpinned or vulnerable packages |
| An insider / leaked laptop | Read secrets, patient data | `.env` in git, secrets in logs, unencrypted backups |

Out of scope for this document (not ignored, just not claimed):
physical theft of the VPS host, attacks on Plivo/Razorpay/Meta
themselves, and social engineering of clinic staff.

## Controls built (per layer)

### Authentication & authorisation

- bcrypt passwords (72-byte limit enforced), no plaintext anywhere.
- JWT: HS256 **pinned** (`ALGORITHM = "HS256"`, `algorithms=[HS256]`
  on decode), secret from `JWT_SECRET` env only, ephemeral
  per-process secret when unset (logins die on restart). Access
  15 min, refresh 7 days, token type checked (`access` vs
  `refresh` — a refresh token cannot pose as an access token).
- No self-registration: accounts are created by the operator
  (`python -m receptionist.cli create-user`). Roles owner / doctor /
  receptionist; owner-only routes (audit, users, billing, settings)
  return 403 for other roles.
- Every dashboard/API route requires a Bearer token; `/health`
  and `/metrics` are public by design (no patient data), and the
  webhooks are public by necessity (the providers cannot present a
  JWT) — they are protected by signatures instead (below).

### Multi-tenancy

- `clinic_id` on every table, app-level scoping on every query,
  plus Postgres Row-Level Security as defence in depth (the API
  connects as the restricted `receptionist_app` role, which owns
  nothing — RLS applies in full; provisioning runs as the owner).
- `SET LOCAL app.current_clinic_id` per transaction, so a pooled
  connection can never leak one clinic's identity into the next
  checkout. Verified: GUC unset sees zero rows; cross-clinic
  INSERT refused; cross-tenant reads/writes return 404/empty.
- Audit log is append-only (no UPDATE/DELETE policy, no code path).

### Webhook verification (all fail closed except Plivo dev mode)

- Plivo: `X-Plivo-Signature-V3` HMAC-SHA256, nonce-checked; forged
  signature → 403. **Dev-mode exception:** with no
  `PLIVO_AUTH_TOKEN` the endpoint accepts with a loud warning —
  production must set the token.
- Razorpay: HMAC-SHA256 over the raw body, event-id deduplication
  (replay applies nothing twice); no secret → 503, bad signature →
  401. Never applies an unverified billing event.
- WhatsApp: `X-Hub-Signature-256` (App Secret); no secret → 503,
  bad signature → 401.
- All three are re-verified by tests on every run
  (`tests/test_step5_security.py`, plus the Step 2/4 suites).

### Input validation & injection

- Pydantic strict validation on every write body (unknown doctor,
  past time, closed day, bad phone → 422; double-booking → 409).
- SQL injection: all queries are parameterised (SQLAlchemy); no
  string-built SQL except the role-name whitelist in
  `create_app_role` (validated to letters/digits/underscore) and
  the advisory-lock key (a hash input, not SQL). Injection-shaped
  inputs are tested: they are rejected or stored literally, and the
  tables survive.
- XSS: the plain-HTML dashboard escapes every patient field with
  `html.escape`; the API returns JSON (`application/json`), never
  HTML. XSS-shaped strings are tested in both.
- Phone numbers are masked in logs (last 4 digits only) and in
  Sentry events (see below); transcripts are never logged whole.

### HTTP hardening

- Security headers on every response (tested): HSTS
  (`max-age=31536000; includeSubDomains`), CSP
  (`default-src 'self'; frame-ancestors 'none'; base-uri 'self';
  form-action 'self'`), `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy:
  strict-origin-when-cross-origin`.
- CORS: same-origin by default — the Next.js dashboard reaches
  FastAPI through its own same-origin proxy, so the API needs no
  cross-origin access. Dev allows `localhost:3000` /
  `127.0.0.1:3000`; `CORS_ORIGINS` (comma-separated) overrides
  explicitly; empty means no cross-origin access. Unknown origins
  get no `Access-Control-Allow-Origin` (tested).
- Rate limits: 120/min API, 10/min login, 30/min webhooks, keyed
  per-clinic + per-IP, so one clinic's spike cannot starve another
  (load-tested).

### Secrets & dependencies

- Secrets come from the environment only, never from config.yaml,
  the database, or git. `.env` is gitignored; `.env.example` holds
  placeholders only.
- All dependencies are **pinned exactly** (`requirements.txt`,
  `requirements-dev.txt`, `frontend/package.json`) — verified by
  the Step 5 audit. Re-pin deliberately (`pip freeze` after a
  tested upgrade), never by letting a range drift.
- `pip-audit` (see "Audit results" below) and `gitleaks` are run
  in Step 5; the grep-based fallback is `scripts/secret_scan.sh`.
- Backups are `pg_dump` custom-format + SHA-256 manifest, kept
  30 days, restore-verified (see `scripts/backup.sh`,
  `scripts/restore_verify.sh`).

### Monitoring & detection

- Prometheus `/metrics` (counters/histograms, no PII labels),
  Grafana dashboard, Uptime Kuma monitors, Sentry (env-gated,
  PII-scrubbed — phone numbers are masked before any event leaves
  the process, request bodies and tokens are dropped). Alerting
  rules: call failure rate, p95 latency, Postgres disk, webhook
  failures (see `monitoring/prometheus/alerts.yml`).

### Billing & messaging abuse

- Subscription state is webhook-only; a settings PATCH cannot flip
  it. Failed payments get a 7-day grace window, then service
  refuses (402 / spoken refusal / MCP tool error).
- Reminders are 1:1 only — no bulk/blast endpoint exists. DND /
  blocklist is checked before any channel; WhatsApp needs an
  explicit opt-in **and** an approved template; the sending window
  is a configurable guard (see `docs/compliance-dlt.md`).

## Audit results (Step 5, 2026-11-14)

### pip-audit — 3 findings in 2 packages, no fix available

Run: `python -m pip_audit -r requirements.txt` — 102 dependencies
scanned, 3 known vulnerabilities, **all in the latest released
versions** (no `fix_versions` published):

| Package | Version | Finding | Why it is accepted (for now) |
|---|---|---|---|
| python-jose | 3.5.0 (latest) | PYSEC-2026-4298: HMAC init accepts DER-encoded public keys lacking PEM armor/SSH prefixes | We use **HS256 with a symmetric secret only** and pin `algorithms=[HS256]` on decode. No asymmetric key is ever supplied, so the vulnerable code path (asymmetric-key parsing in HMAC init) is unreachable from our calls. Re-check on every python-jose release; migrate to PyJWT if a fix lands for the asymmetric path or if ES/RS support is ever needed. |
| ecdsa | 0.19.2 (latest) | PYSEC-2026-1325 (×2): Minerva timing attack on P-256 `sign_digest()` | `ecdsa` is a transitive dependency of python-jose, used only for ES256/ES384 signing. We never sign or verify with ECDSA (HS256 only), so `sign_digest()` is never called. Same re-check rule as above. |

Neither finding is exploitable in this configuration, and neither
has an upgrade path today. They are **accepted risks, not fixed
risks** — the re-check is: run `pip-audit` after every dependency
change and before every release; if a fix version appears, upgrade
and re-run the suite.

### Secret scan — clean

- `gitleaks detect` (v8.28.0) over the full history (16 commits):
  **no leaks found**.
- Grep fallback (`scripts/secret_scan.sh`): clean (test doubles
  and redacted docs excluded by design; private keys are never
  acceptable anywhere, tests included).

### Dependency pinning — complete

`requirements.txt`, `requirements-dev.txt` and
`frontend/package.json` are all exact-pinned (verified 2026-11-14;
`npm audit` run separately — see the Step 5 report).

## How to report a vulnerability

Email the operator (Khushi) with: what you found, how to
reproduce it, and what data it exposes. Do **not** open a public
GitHub issue for a live vulnerability, and do not test it against
real patient data. The operator will acknowledge within 3 business
days, fix or mitigate, and credit the reporter in the release
notes unless they ask not to be named. There is no bug bounty.

## Residual risks (stated plainly)

- **No WAF, no pen-test.** The headers, validation and rate limits
  above are the perimeter. A dedicated penetration test has never
  been run; budget one before the first paying clinic.
- **Demo-mode bypasses.** With `BILLING_ENFORCED=false` (the
  default) there is no payment gate; with no `PLIVO_AUTH_TOKEN`
  the Plivo webhook accepts unverified; the SQLite fallback has no
  RLS, no durable audit, and in-memory-only opt-ins/blocklists.
  **None of these may be true in production** — the production
  checklist is: Postgres + restricted role + `JWT_SECRET` +
  `PLIVO_AUTH_TOKEN` + `BILLING_ENFORCED=true` + Razorpay/WhatsApp
  secrets set.
- **Single-VPS blast radius.** One Docker Compose host holds the
  API, Postgres, Redis and monitoring. A host compromise or disk
  failure takes everything; backups (nightly dumps + WAL plan)
  are the recovery path, not redundancy. Multi-host / managed
  Postgres is a later step.
- **No real KMS.** Secrets live in environment files on the VPS
  (and in `.env`, never in git). If the host is breached, the
  secrets on it are breached. A vault (or the VPS provider's
  secrets manager) is the upgrade.
- **Sentry / Prometheus exposure.** `/metrics` is public by
  necessity (Prometheus scrapes without a login) — restrict it at
  the reverse proxy to the monitoring network. Sentry is off
  without a DSN, but a misconfigured DSN would send (scrubbed)
  error reports to a third party.
- **Voice providers are third parties.** Sarvam/Deepgram/Gemini
  calls leave the server with audio/text; Plivo carries the call.
  Patient audio is not stored by this product, but it transits
  those providers — their DPA / data-residency terms apply, and
  the DPDP notice at the clinic must say so.
- **No DLT registration yet.** The code enforces the gates; the
  registrations (Principal Entity, headers, templates, per-clinic
  Plivo applications) are still human steps — see
  `docs/compliance-dlt.md`.
