# Objection Handling — Honest Answers, No Pressure

Rules: agree with the true part first, answer in one or two sentences, offer
proof (demo/pilot data), never argue, never invent a customer or a number.
If the answer is still no, thank them and stop. A clean no today beats a
forced yes that churns in week two.

---

## "AI will make errors / wrong bookings."

> "It can mishear — any system can, including a busy human. That's why it
> reads back name, date and time, sends a confirmation, and puts anything
> unsure into a human review queue instead of guessing. In the pilot,
> zero double-bookings is a pass condition, and you'll see every booking
> in the daily digest. Judge the error rate on your own 14 days."

## "Patients prefer a human."

> "Many do — and during clinic hours they should get one. This is for the
> calls that currently get *nobody*: after hours, lunch, busy line. The
> caller is told it's an AI assistant and can ask for a human anytime.
> A answered call with a human option beats a missed call, every time."

## "It's costly / we don't have budget."

Do their maths first (see `v2-ship-plan.md` §3). If it doesn't clear ~3×
the fee on *their* numbers, say so and walk away.

> "Then don't buy the monthly plan. The pilot is priced so one or two
> recovered bookings cover it — and if the 14-day pass bar isn't met,
> you don't continue. If even that maths doesn't work for your clinic,
> I'd rather tell you now than sell you something you'll cancel."

Never discount below telephony + support cost to win the logo; offer the
smaller pricing option instead (see `pilot-offer.md`).

## "What about patient privacy?"

> "Only booking details are collected — name, phone, service, time. Personal
> details are redacted in logs, transcripts are visible only to people you
> name, and retention and deletion terms are written into the pilot agreement.
> Your patient data is never used to train models without your written
> consent, and we don't do bulk WhatsApp marketing with it."

Do not claim certifications (HIPAA, ISO, etc.) that have not actually been
obtained. If asked, say exactly what is and isn't in place.

## "Doctor trust / my reputation is at stake."

> "Correct — which is why it only speaks facts you approve in writing:
> timings, services, fees. It never diagnoses, never recommends treatment,
> and escalates anything medical. You approve the exact greeting before
> go-live, and you can switch it off and forward calls back anytime."

## "We already have a receptionist."

> "Good — keep them. This covers the hours and moments they can't: nights,
> Sundays, lunch, and when they're already on a call or with a patient.
> Your team gets a morning list of bookings and callbacks instead of
> discovering missed calls. Most clinics use it as overflow, not replacement."

## "Setup will take my time."

> "One 30-minute setup call: timings, services, approved fees, holidays,
> emergency contact. We configure and test; you approve the greeting and
> one test booking. No live number until the checklist passes and you
> sign off. If setup needs more than that from you, that's our problem,
> not yours."

## "Will it understand Hindi / Hinglish / our patients' accent?"

> "Let's test it right now, in your words — that's the demo. It handles
> Hindi, Hinglish, and English, confirms by read-back, and hands off to a
> human when it's unsure rather than guessing. If your patients' way of
> speaking doesn't work in the demo, don't take the pilot."

Never claim a language/dialect works until it has been demoed with that
clinic's own phrasing.

## "What if it's an emergency, or they ask for medical advice?"

> "Two hard rules. Emergency words — severe pain with swelling, bleeding
> that won't stop, breathing trouble, accident — trigger escalation to
> your emergency number/human and advice to seek emergency care; it does
> not try to book-and-forget. Medical questions — 'which medicine, is this
> serious, what treatment do I need' — get a polite refusal and an offer
> of an appointment or a human. You'll see both in the 2-minute demo."

## "Send details on WhatsApp / I'll think about it."

> "Of course — I'll send the one-pager. So I don't keep disturbing you,
> shall I check back on [specific day], or would you prefer I don't
> follow up?" *(Then honour the answer exactly. One agreed follow-up, max.)*

## "Another company offered cheaper / more features."

> "Compare on three things: does it book into your real calendar without
> double-booking, does it refuse medical advice and escalate emergencies,
> and can you exit after a 14-day pilot with your data? If they beat us
> on those, take them. I'll still show you our demo so you can compare fairly."

---

## Foreign practices (US/UK first) — additional objections

Same rules, plus: foreign pricing is **proposed, pending Ashish's
approval** (US USD 1,500 + USD 497; UK GBP 1,200 + GBP 397; CA
CAD 2,000 + 697; AU AUD 2,300 + 797; UAE AED 5,500 + 1,797) — never
quote it as final, and never quote India Option A (₹15,000 + ₹5,000,
approved for India only) to a foreign practice. Full gates:
`compliance-us-uk.md`; offer: `proposal-us-uk.md`; demo:
`demo-script-foreign.md`. Demos use fictional callers only.

### "Are you HIPAA compliant?" (US) / "Are you UK GDPR compliant?" (UK)

> "Not yet, and I won't claim otherwise. Today's demo uses fictional
> callers only — no real patient data. A live pilot starts only after
> [US: signed BAAs with every vendor that touches patient data,
> recording-consent setup for your state, access logs, retention
> terms, and an incident contact / UK: a data processing agreement,
> your lawful basis and privacy-notice update, residency/transfer
> terms, and recording transparency] are actually in place, plus
> conditional forwarding from your number and one real test call.
> The checklist is in the proposal. If that timeline doesn't work
> for you, I'd rather lose the sale than mislead you."

Never say "HIPAA certified/ready" (there is no official HIPAA
certification), "GDPR compliant" as a blanket claim, or name any
certification (ISO 27001, SOC 2) not actually obtained. If they need
compliance in place before even a demo conversation, accept the no
cleanly.

### "Your team / data is in India — where does patient data go?"

> "Fair question, and the answer goes in writing before any live
> call, not after. Booking data is minimised — name, phone, service,
> preferred time; no clinical detail, insurance IDs, or card details.
> Where it's hosted, which vendors process it, and who can access it
> are listed in the [BAA / DPA] annex. [UK: India has no UK adequacy
> regulations, so transfers need a safeguard such as the UK IDTA or
> the UK addendum to the EU SCCs plus a transfer risk assessment —
> or processing stays in the UK/EEA; we confirm that with qualified
> advice, we don't assume it.] Support access is named people only,
> logged, and patient data is never used to train models without
> your written consent. If the residency terms don't satisfy your
> compliance adviser, don't sign — the demo proof isn't worth a
> data-protection risk to your practice."

Never claim "data never leaves [country]" unless hosting, vendors,
backups, and support access all genuinely guarantee it. Timezone
half of the same objection: setup/reviews in their hours, urgent
patient matters escalate to their number (not to India), support
response times written into the pilot terms.

### "Will patients understand it / accent concerns?"

> "Test it now, in your patients' phrasing — that's the demo. It's
> English-first for the first pilots, it discloses it's an AI,
> reads back name, date, and time, offers a human, and hands off
> when unsure instead of guessing. Throw your hardest realistic
> phrasing at it: names, dates, 'how much is an implant?' If it
> doesn't sound right for your patients, don't take the pilot —
> and I won't promise another language or accent until it's been
> demoed in your clinic's own phrasing."

Do not get defensive about accent — yours or the system's. The
fictional demo call is the evidence; if it fails their test, that
is a legitimate no.

### "It costs too much" (foreign pricing)

Run their maths first (missed calls/week × 4.33 × booking rate ×
implant/aligner case value). If it doesn't clear ~3× the proposed
fee, say so and walk away — same rule as India, bigger numbers.

> "The pricing is proposed, pending final confirmation before any
> invoice — proposed [USD 1,500 setup + USD 497 first month / GBP
> 1,200 + GBP 397], with telephony/provider usage stated separately
> in writing, and 50% of setup as advance only once pricing, the
> payment route, and the signed agreement are in place. Judge it
> against one recovered implant or aligner case and the written
> pass bar: at least 5 after-hours calls, at least 3 bookings, zero
> double-bookings in 14 days, or the exit/refund terms apply. If
> your missed-call maths doesn't clear roughly three times the fee,
> my honest advice is don't buy it."

Never discount to win a logo, never improvise Canada/Australia/UAE
monthly rates (to be set on approval), never convert to INR for
them, and never name a payment route (Stripe/Wise/PayPal) until it
is confirmed with CA/bank — "by the confirmed route in your
currency, against a proper export invoice" is the whole answer
until then.

### "We already have a receptionist / answering service / voicemail."

> "Keep them — this isn't a replacement. Your receptionist covers
> the day; this covers [early Friday close / weekends / evenings /
> lunch / busy-line overflow], the hours implant and aligner
> enquiries currently reach voicemail. An answering service takes
> messages; this books the consult, confirms it, refuses medical
> questions safely, and gives you a prioritised morning digest.
> Compare on bookings made, not messages taken — the 14-day pass
> bar measures exactly that, and your team confirms whether it
> actually saved front-desk time."

If their current cover already books after-hours appointments well,
say so and stop; do not invent a gap their hours don't have.

### "Patients must know it's AI — disclosure / recording law?"

> "They are told, at the start of every call: it's an AI assistant
> for [Practice Name], whether the call is recorded/transcribed and
> why, and how to reach a human. [US: recording consent varies by
> state — one-party vs all-party, and the caller's state matters —
> so we confirm your state's rule and set the greeting accordingly
> before go-live, including any AI-disclosure requirement. / UK:
> that transparency, the lawful basis for recording, and the
> retention period go in the DPA and your privacy notice.] We never
> present it as a human, and 'let me talk to a person' always hands
> off. If your state/country requires wording we can't meet, the
> pilot doesn't go live."

Never offer to remove the AI disclosure or recording notice to
"sound more human" — that is a hard no, politely stated.

### "Send references / logos" (foreign)

> "This is a new pilot offer; I have no clinic logos to show and
> won't invent any. The demo with fictional callers and your own
> 14 days of data, judged on the written pass bar with exit terms,
> are the proof."

## Hard lines (never say)

- "Zero errors / zero rejections / guaranteed patients or revenue."
- Any testimonial, logo, or clinic name without written permission.
- "Your number will be live tomorrow" before telecom + clinic approval.
- Medical, legal, or compliance claims beyond what is actually implemented.
- "HIPAA compliant/certified/ready" or "UK GDPR compliant" today;
  any certification not actually obtained; "data never leaves
  [country]" or "end-to-end encrypted" unless literally true.
- Foreign pricing as final — it is proposed, pending Ashish's
  approval. India Option A pricing quoted outside India.
- A language/accent capability not demoed in that clinic's phrasing,
  or removing AI disclosure / recording notice to sound human.
