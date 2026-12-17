# DLT / TRAI compliance (Step 5)

Outbound patient messaging in India is regulated. This document is
the operator's checklist: what to register, what the code enforces,
and what is still a human step. It is not legal advice — re-check
the TRAI / DLT portal wording at registration time.

Sources: research report §4 (TCCCPR 2018, number series, WhatsApp
rates) and the Plivo reseller note in `~/workspace/clinic-stack-decision.md`.

## 1. Principal Entity registration (the human step)

Every clinic that sends SMS (or automated voice) in India must
register as a **Principal Entity** on a carrier DLT portal under
TRAI's Telecom Commercial Communications Customer Preference
Regulations (TCCCPR) 2018:

1. Pick a DLT portal (the clinic's carrier — e.g. Jio, Airtel, Vi,
   or the aggregator the SMS provider uses) and create the Principal
   Entity account.
2. Submit KYC: PAN + GST / company incorporation / Udyam document,
   address proof, authorised signatory ID. **Timeline: 2–4 business
   days** for approval.
3. Link the account to the carrier's **Registered Telemarketer ID**.
4. Register a **header** (sender ID, e.g. `CLINIC` / `SRGCLN`) and
   get each **message template** approved (the exact reminder text,
   with `{#var#}` placeholders for name/doctor/time).
5. Only then send SMS reminders. Sending before approval risks the
   messages being blocked — and, for promotional misuse, the
   entity's PAN/GST being blacklisted for up to 2 years.

**Plivo reseller rule (unchanged):** selling the receptionist to a
clinic makes Khushi a Reseller, not a Direct Brand — the pilot
clinic needs **its own approved application under its own
subaccount**, with its own GST / company / Udyam document. Khushi's
Udyam unlocks only her own Plivo account and a demo number. Do not
promise a clinic a live number until its application is approved.

## 2. Number series discipline

| Traffic | Number series |
|---|---|
| Promotional / outbound AI calls | **140 series** |
| Service / transactional calls | **1600** (BFSI/Govt) / **1601** (other sectors, phased from Aug 2026) |
| Automated / promotional calling from a standard 10-digit mobile | **Prohibited** |

Inbound is the safe case: a patient dialling the clinic's published
DID is not telemarketing. Outbound reminders are 1:1 appointment
reminders only — there is no bulk/blast endpoint in this product,
and there must never be one without a separate compliance review.

## 3. Sending window 09:00–21:00 IST

The 09:00–21:00 window binds **promotional** traffic. Appointment
reminders are 1:1 **transactional/service** traffic, so the window
does not legally bind them — but a clinic may still want it as
policy (patients do not want 2am reminders). The code reflects
exactly that:

- `ComplianceConfig.enforce_sending_window` — default **False**
  (correct for transactional reminders). Set
  `DLT_ENFORCE_SENDING_WINDOW=true` to enforce it.
- Window: `DLT_WINDOW_START` / `DLT_WINDOW_END` (defaults
  `09:00` / `21:00`), timezone `Asia/Kolkata` (config
  `window_tz`). Naive times are read as IST, never server-local.
- When enforced, an out-of-window reminder is **deferred, not
  sent**: audit row `reminder_deferred_window`, channel
  `deferred`, not marked sent, retried by the next hourly run.
- The check is in `receptionist/compliance.py`
  (`is_within_sending_window`) and wired through
  `dispatch_reminder(..., enforce_window, ...)` and the reminders
  CLI (`settings.compliance.*`).

## 4. Opt-in + DND scrubbing (code-enforced)

The dispatcher (`receptionist/reminders.py::dispatch_reminder`)
checks, in order, before any send:

1. **DND/blocklist** — `dnd_blocklist` table (Postgres) or the
   in-memory set (SQLite demo). A listed number is never messaged
   on **any** channel: audit `reminder_blocked_dnd`, channel
   `blocked`, not marked sent. Block a number with
   `store.block_phone(phone, reason)`; list it with
   `store.list_blocked_phones()` (Postgres).
2. **WhatsApp opt-in** — no opt-in row means not opted in
   (silence is not consent); STOP / UNSUBSCRIBE / OPT OUT replies
   flip the flag off immediately via the webhook.
3. **Template registry** — `message_templates` table (Postgres).
   Only `approved` templates are sent on WhatsApp; a pending,
   rejected, or unregistered template falls back to SMS (and is
   never attempted on WhatsApp). Register with
   `store.register_template(name, category, status)`.

The registry records *this install's view* of approval: Meta
template approval (WhatsApp) and DLT template approval (SMS) are
the external facts, entered here by the operator once the provider
confirms them. The built-in template is `appointment_reminder`
(utility category, text in `receptionist/whatsapp.py`).

**Demo-mode gap (documented, not hidden):** on the SQLite
fallback there is no durable registry or blocklist — both live in
memory for one process, and only the built-in template counts as
approved. Production runs on Postgres; do not run reminders for
real patients off SQLite.

## 5. WhatsApp rules (unchanged from Step 4, restated)

- One utility template, approved by Meta before any send.
- Business-initiated template messages are charged at the utility
  rate (₹0.115/msg + GST, 1 Oct 2026 rate card); the 24-hour
  customer-service window governs *replies*, not template sends
  (DV-50).
- One sender per install (DV-41) — per-clinic senders are still
  open; the webhook attributes statuses/STOP replies to the
  default clinic.

## 6. DPDP-conscious retention policy

Patient data is health-adjacent. Retention periods (policy, in
`receptionist/compliance.py::RETENTION_DAYS`):

| Data | Retention | Reason |
|---|---|---|
| Call transcripts / recordings | 90 days | Long enough to resolve booking disputes, short enough to limit exposure |
| Reminder audit rows | 1 year | Delivery proof for reminder disputes |
| Audit log | 1 year | Operator accountability |
| Billing events (webhook payloads) | 8 years | GST record-keeping |
| DND/blocklist | Never auto-purged | A block must outlive every retention window |

**Not yet built:** the purge job itself. Retention is policy
only in Step 5 — the operator must schedule a purge (e.g. a
monthly job deleting `call_logs_pg` rows older than 90 days)
before real patient traffic, and record it here when it lands.
Call recordings are not stored by this product today (transcripts
only); if recording is ever enabled, the same 90-day rule and an
explicit patient notice apply.

## 7. Operator checklist before messaging real patients

- [ ] Clinic's Principal Entity registration approved (2–4 days)
- [ ] Header + reminder template approved on DLT (SMS) and Meta (WhatsApp)
- [ ] Template registered `approved` in this install
      (`register_template("appointment_reminder", "utility", "approved")`)
- [ ] Clinic's own Plivo application approved; number live
- [ ] Decide the sending-window policy (`DLT_ENFORCE_SENDING_WINDOW`)
- [ ] Purge job scheduled for the 90-day transcript retention
- [ ] Privacy notice at the clinic tells patients calls may be
      transcribed and reminders sent, with an opt-out (STOP)
