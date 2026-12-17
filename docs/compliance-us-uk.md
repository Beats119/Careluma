# Compliance Checklist — US, UK, and Other Foreign Markets

**Status today: not HIPAA compliant, not UK GDPR compliant.** The
product has safety guardrails, PII redaction in logs, access control,
and audit logging, but compliance is vendors + contracts + process,
not features. Nothing in this document is legal advice; each gate
needs confirmation from the clinic and, where marked, qualified
advice before a live pilot.

> **Demo-no-PHI rule (absolute):** demos, screenshots, recordings,
> and sales material use fictional callers only. Never enter, speak,
> or show a real patient's name, phone number, health detail, or
> record in a demo — including "just to test it" with the clinic's
> real data. If a prospect sends real patient data unprompted, do not
> process it; tell them, and delete it.

## 1. USA — HIPAA practical checklist

A dental practice handling protected health information (PHI) is
typically a HIPAA covered entity; a vendor that creates, receives,
maintains, or transmits PHI for it is a business associate. Even a
name + phone number + "implant consult" can be PHI in context, so
treat booking data as PHI unless qualified advice says otherwise.

- [ ] **BAA inventory:** list every vendor that could touch PHI —
      telephony/number provider, speech-to-text, LLM, text-to-speech,
      hosting/database, messaging (SMS/email), error monitoring,
      backups, support tooling. For each: does it sign a Business
      Associate Agreement (BAA) on the plan we would actually buy?
      No BAA → that vendor does not touch live US patient data.
- [ ] **Our BAA with the clinic:** signed business associate agreement
      covering permitted uses, safeguards, subcontractors,
      breach notification, return/destruction of PHI at exit.
- [ ] **PHI minimisation:** collect only what booking needs (name,
      phone, service, preferred time). No diagnosis, no treatment
      history, no insurance/member IDs, no payment card details on
      calls. Prompts and FAQs must not solicit clinical detail;
      medical questions get the safe refusal + human offer.
- [ ] **Recording consent by state:** call-recording law varies —
      some states are one-party consent, others require all-party
      consent, and the caller's state matters too. Confirm the rule
      for the clinic's state(s) and set the greeting/recording notice
      accordingly ("This call may be recorded…"). Same check for
      voicemail transcription and AI disclosure requirements.
- [ ] **Access control and logs:** named accounts only, least
      privilege, strong passwords/MFA where available, per-clinic
      data isolation, audit logs of who viewed/changed bookings and
      transcripts, logs themselves free of unnecessary PHI.
- [ ] **Encryption and hosting:** TLS in transit, encryption at
      rest, hosting region and subprocessors documented, backups
      encrypted with tested restore, secrets never in git/logs.
- [ ] **Retention and deletion:** agreed retention period for
      recordings/transcripts/bookings, deletion process at pilot
      exit, and how the clinic exports its data.
- [ ] **Incident contact and process:** named contact on both sides,
      how a suspected breach is reported and within what timeframe,
      and who notifies whom. Write it down before go-live, not during
      an incident.
- [ ] **Workforce/process basics:** who on our side can access US
      clinic data, training on PHI handling, no PHI in personal
      email/chat/tickets, device security for anyone with access.
- [ ] **State extras:** check state privacy/consumer-health-data
      laws and dental-board advertising rules that may apply to the
      clinic's state; the clinic's own counsel confirms.

Gate: no live US calls until BAA chain, recording-consent setup,
hosting/access controls, and incident process are in place and one
real test call passes.

## 2. UK — UK GDPR and PECR checklist

The clinic is normally the controller of patient data; we act as
processor. Health data is special-category data under UK GDPR, so
the bar is higher than ordinary contact details.

- [ ] **Data processing agreement (DPA):** Article 28 terms —
      subject matter, duration, nature/purpose, data categories,
      confidentiality, security measures, sub-processor list and
      change notice, assistance with data-subject rights, deletion/
      return at exit, audit rights.
- [ ] **Lawful basis and special-category condition:** the clinic
      identifies its lawful basis (e.g. contract/legitimate interests
      for booking) and Article 9 condition for health data; we do
      not invent one for them. Privacy notice at the clinic updated
      to mention the AI receptionist, recording, and processors.
- [ ] **Data residency and transfers:** where data is hosted and
      processed (including STT/LLM/TTS vendors and support access
      from India). India has no UK adequacy regulations, so transfers
      need an appropriate safeguard (e.g. UK IDTA or UK addendum to
      EU SCCs) plus a transfer risk assessment — or keep processing
      in the UK/EEA. Confirm with qualified advice; do not assume.
- [ ] **Recording transparency:** callers told at the start that
      they are speaking to an AI assistant, whether the call is
      recorded/transcribed, why, and how to reach a human. Lawful
      basis for recording documented; retention period stated.
- [ ] **Data minimisation and security:** booking-only fields, PII
      redaction in logs, per-clinic isolation, named accounts,
      audit logs, encryption in transit/at rest, tested backups.
- [ ] **Rights and incidents:** process to support access/erasure
      requests within UK GDPR timelines, personal-data-breach
      notification duties (processor → controller without undue
      delay), named incident contact on both sides.
- [ ] **PECR-safe B2B outreach:** business email to a named owner/
      manager at a practice must still respect PECR and UK GDPR —
      legitimate-interests assessment, clear sender identity, easy
      opt-out honoured immediately, no bulk blasts, no purchased
      lists, no cold WhatsApp. Sole traders/partnerships can have
      consumer-like protections; when in doubt, ask first or use the
      contact form.
- [ ] **Messaging to patients:** appointment confirmations/reminders
      only on the basis the clinic documents (e.g. contract/
      legitimate interests), with opt-out honoured; marketing
      messages are out of scope for the pilot.

Gate: no live UK calls until the DPA, transfer mechanism, recording
transparency, and clinic privacy-notice update are in place and one
real test call passes.

## 3. Canada, Australia, UAE — brief notes

- **Canada:** federal PIPEDA plus provincial privacy laws (some
  provinces have substantially similar or health-specific statutes,
  e.g. Ontario PHIPA for health information custodians). Confirm
  which regime the practice falls under, sign the required
  service-provider terms, and check data-residency expectations.
  Outreach and patient messages must respect CASL (consent,
  identification, unsubscribe) — no bulk email, no cold WhatsApp.
- **Australia:** Privacy Act 1988 and the Australian Privacy
  Principles (APPs) — health information is sensitive information;
  confirm collection notices, cross-border disclosure (APP 8)
  before processing from India, security (APP 11), and breach
  notification duties. Email outreach must comply with the Spam
  Act (consent, sender identification, functional unsubscribe).
- **UAE:** federal personal-data protection law plus health-sector
  and telecom rules that can restrict health-data hosting/transfer
  and VoIP-style services; confirm with local advice before any
  live pilot. WhatsApp only where the clinic publicly lists it for
  business contact; otherwise email/contact form/LinkedIn.

These are starting points for qualified local advice, not a
substitute for it. The same demo-no-PHI rule applies everywhere.

## 4. Must-not-claim list

Never say or imply, in outreach, demos, decks, the landing page, or
contracts, until it is actually true and evidenced:

- "HIPAA compliant", "HIPAA certified", or "HIPAA-ready" as a
  product claim (there is no official HIPAA certification).
- "GDPR compliant" / "UK GDPR compliant" as a blanket product claim.
- Any certification not actually obtained (ISO 27001, SOC 2, etc.).
- "Your patient data never leaves [country]" unless hosting,
  vendors, backups, and support access all genuinely guarantee it.
- "End-to-end encrypted" for calls/recordings unless that is
  literally the implemented design.
- "Zero errors", "guaranteed bookings/revenue", or invented
  testimonials, logos, or patient numbers.
- "Live tomorrow" or any live date before the compliance, telephony,
  payment, and clinic-approval gates pass.
- Medical capability: no diagnosis, triage, treatment, or dosage
  advice — the system refuses and escalates, by design.
- Language/accent capability that has not been demoed in that
  clinic's own phrasing.
- Prices other than the approved founding table — founding pricing was approved 2026-12-18; Ashish's
  approval** (see `foreign-client-playbook.md` §2).

What we can say truthfully today: the demo runs on fictional
callers; safety guardrails (emergency escalation, medical-advice
refusal, human handoff) and PII redaction are built and tested;
per-clinic isolation, audit logs, and readiness checks exist; and a
live pilot starts only after the gates in this document pass.

## 5. Pre-live gate summary (every foreign pilot)

1. Country checklist above complete, with contracts signed.
2. Clinic approves greeting, hours, services, and fees in writing.
3. Telephony forwarding set up and fallback tested
   (`foreign-client-playbook.md` §9).
4. Payment/tax/FX route confirmed with CA/bank
   (`foreign-client-playbook.md` §8).
5. One real test call in-country passes end to end.
6. Incident contact, retention/deletion, and exit terms agreed.

If any gate fails, the pilot does not go live — the demo and the
honest checklist are the offer until then.
