# v2 Ship Plan — Clinic / Dental AI Voice Receptionist

**Owner:** Ashish Kumar Maurya  
**Status date:** 16 Dec 2026  
**Truthful status:** v1 is **local only, not live**. No real Plivo call, clinic,
payment, WhatsApp sender, or VPS deployment has been proven yet. Pricing is
not finalised and the repo has not been pushed for this release. Do not sell
this as a live, proven product.

**Goal:** Earn honestly toward a Royal Enfield for Ashish's father by selling
a small, measurable pilot first — demo first, advance before live setup, and
no promise that cannot be checked in 14 days.

> No fake testimonials, logos, patient counts, or revenue claims. No guarantee
> of zero rejection or zero errors. No live phone number is promised until
> Plivo/telecom approval and the clinic's written approval are both in hand.

---

## 1. Positioning

**For:** Single-location and small-chain dental clinics first; then general
clinics with appointment-led front desks (physio, dermatology, eye, ENT).

**One line:** *An after-hours and overflow voice receptionist that answers
when your front desk can't, books into your calendar, and escalates anything
medical or urgent to a human — it never gives medical advice.*

**Why dental first:** High value per booked treatment, many after-hours
enquiries (pain, braces, implants, cleaning), repeat/recall visits, and a
clear missed-call cost the owner can calculate. The pitch is arithmetic,
not "AI magic."

**What it is / is not**

| It is | It is not |
|---|---|
| Booking, rescheduling, timings, fees the clinic has approved, directions | Diagnosis, treatment advice, prescriptions, triage |
| After-hours + busy-line cover, missed-call callback list | A replacement for a good human receptionist |
| Hindi / Hinglish / English conversation, with human handoff | A guarantee every caller will like talking to AI |
| Owner digest: bookings, missed calls, no-show/recall follow-ups | A medical record system |

## 2. What v2 adds (coordinator scope)

1. **Safety guardrails** — emergency escalation (chest pain, breathing
   difficulty, heavy bleeding, accident, suicidal intent → advise emergency
   services / clinic's emergency number, alert human, do not book-and-forget);
   medical-advice boundary (refuse politely, offer appointment/human);
   human handoff on request, confusion, anger, or low confidence;
   PII redaction in logs/transcripts (phone, OTP, card, Aadhaar-like numbers).
2. **Growth loop** — missed-call ROI view, daily owner digest, recall list
   (cleaning/check-up due), no-show follow-up queue, missed-call priority
   (repeat caller / after-hours / treatment keyword first).
3. **Readiness API** — one check that reports config, calendar, telephony,
   WhatsApp template, and guardrail status as ready / not-ready, so "live"
   is a checklist result, not a feeling.
4. **Demo scenarios** — scripted, repeatable demos (see sales one-pager):
   after-hours booking, Hindi/Hinglish booking, emergency escalation,
   medical-advice refusal, human handoff, double-booking prevention.
5. **Frontend Growth page + landing proof section** — ROI calculator with
   owner-entered numbers, demo scenarios, safety boundaries, pilot pass bar.
   "Proof" means demo + pilot metrics, never invented logos/testimonials.

## 3. Missed-call ROI — script and maths

Ask, don't assert. Let the owner supply the numbers:

> "Sir/Ma'am, roughly how many calls go unanswered in a week — after hours,
> lunch, or when the front desk is busy? And what is an average first
> treatment worth here? Let's do your maths, not mine."

```
Recoverable bookings / month = missed calls per week × 4.33
                               × % who would have booked if answered
Recoverable revenue / month  = recoverable bookings × average treatment value
Net gain                     = recoverable revenue − monthly fee
```

**Illustrative example only (owner must replace with real numbers):**
5 missed calls/week × 4.33 = ~22/month; if only 1 in 4 would have booked
(25%) → ~5 bookings; at ₹1,500 average value → ~₹8,100/month. One recovered
implant/braces case pays for many months — but never promise that case.

Conservative rule: if the owner's own maths does not clear **3× the monthly
fee**, do not push the sale; offer the pilot only if they still want data.

## 4. Live gates checklist (all must pass before any live number)

- [ ] Clinic written approval: timings, services, approved fees, holidays,
      emergency number, escalation contact, languages.
- [ ] Plivo (or chosen provider) account, KYC, number, and call recording /
      consent wording approved for India; test call on the real number.
- [ ] Calendar connected; double-booking test passed (two simultaneous
      requests for one slot → one booking, one alternative offered).
- [ ] Guardrail tests passed: emergency, medical-advice refusal, human
      handoff, abusive/angry caller, PII redaction in logs.
- [ ] WhatsApp: approved sender + templates (DLT/WhatsApp policy), opt-in
      wording; no bulk/promotional blasting.
- [ ] VPS/hosting, HTTPS, backups, uptime alert, and a named human who gets
      failure alerts; rollback = forward calls back to clinic number.
- [ ] Privacy: data retention period, who can see transcripts, deletion on
      request, no training on clinic/patient data without written consent.
- [ ] Payment: invoice, advance received, refund/exit terms agreed in writing.
- [ ] Pilot metrics dashboard/digest verified with demo data, then cleared.
- [ ] Owner sign-off on the exact greeting: caller is told it is an AI
      assistant and can ask for a human.

If any box is unchecked, the honest line is: *"Demo today, live only after
these checks — I won't put your patients on an untested number."*

## 5. Ship sequence

1. **Demo-ready (now):** local demo scenarios + Growth page + ROI calculator.
2. **Paid pilot (14 days):** one clinic, one number/overflow route, pass bar
   in `pilot-offer.md`. Advance before telephony/VPS spend.
3. **Review with data:** bookings, missed calls recovered, errors, handoffs.
   Continue, fix, or stop — owner's call, no lock-in pressure.
4. **Only then:** monthly plan, second clinic, testimonials *only* with
   written permission and real numbers.

## 6. Tomorrow's client action plan (summary)

Full scripts in `pilot-offer.md`.

1. List 15 warm/known contacts and publicly listed local dental clinics.
   No purchased lists, no bulk WhatsApp, no scraping private numbers.
2. Message/call 10–15, one by one, personalised; goal is a **15-minute demo**,
   not a sale on the first touch. Expect rejections; log every reply.
3. Run the 2-minute demo, do the owner's ROI maths, offer the 14-day pilot.
4. Ask for the advance to book setup. "I'll think" → leave one-pager, agree
   a specific follow-up day, stop there.
5. Evening: count demos booked / pilots offered / advances. That count —
   not hope — is tomorrow's score.

## 7. Risks and honest mitigations

| Risk | Mitigation |
|---|---|
| AI mishears name/time | Read-back confirmation, SMS/WhatsApp confirmation, human review queue |
| Patient dislikes AI | Disclose AI upfront, instant human option, after-hours-first positioning |
| Emergency caller | Escalation script + human alert; never diagnose |
| Low call volume in pilot | Pass bar counts real calls; extend once or refund per terms — decide before starting |
| Telecom/WhatsApp approval delay | Sell demo + pilot start date *after* approval; never promise a live date you don't control |
