# Demo Script — Foreign Practices (US/UK First), Exact 20 Minutes

For Ashish running a live demo with an independent implant/Invisalign
practice owner or practice manager. Companion docs:
`foreign-client-playbook.md` §5 (summary table), `proposal-us-uk.md`
(the offer you close into), `compliance-us-uk.md` (gates and
must-not-claim list), `objection-handling.md` (replies).

> **Rules that do not bend:**
>
> - **Fictional callers only.** Never type, speak, or show a real
>   patient's name, number, or health detail — including "just test it
>   with ours." If they offer real data, decline on the call: *"Let's
>   keep today fictional; real data only enters after the compliance
>   gates in the proposal."* If they send real patient data
>   unprompted, do not process it; tell them and delete it.
> - **Foreign pricing is PROPOSED, pending Ashish's approval** (US
>   USD 1,500 + USD 497; UK GBP 1,200 + GBP 397; CA CAD 2,000 + 697;
>   AU AUD 2,300 + 797; UAE AED 5,500 + 1,797). Say "proposed, subject
>   to final confirmation before any invoice" every time. India
>   Option A (₹15,000 + ₹5,000, approved) is India-only — never quote
>   it to a foreign practice or mix the two.
> - **Not HIPAA / not UK GDPR compliant today.** Say it before they
>   ask (minute 14:00). No live date until gates + one real
>   in-country test call pass.
> - One follow-up maximum, only if agreed. A clean no ends it.

## Before the call (30 minutes ahead, not counted in the 20)

- [ ] Re-verify on the practice's own website: hours/gap (early close,
      Friday, weekends, lunch), implant/aligner services, owner or
      manager name. Fix your notes if facts changed; never pitch a
      wrong gap.
- [ ] Configure the demo with their practice name, hours, and services.
      Fictional caller personas ready: evening implant enquiry,
      aligner enquiry, medical-advice asker, emergency wording,
      "talk to a person", same-slot-again caller.
- [ ] Run the foreign demo once end to end yourself, screen-share
      ready, terminal font large enough to read on a shared screen:

      ```bash
      cd ~/workspace/clinic-voice-receptionist
      python -m receptionist.demo --foreign --country US
      # UK practice instead:
      python -m receptionist.demo --foreign --country UK
      # Also supported: --country CA | AU | AE
      # Check flags in your build if anything differs:
      python -m receptionist.demo --help
      ```

- [ ] Dashboard up and logged in (fictional/demo data only), Growth
      page open in a second tab/window so minute 12:00 is clicks, not
      loading screens. Know the click path cold (see 12:00–14:00).
- [ ] ROI inputs blank/ready to type *their* numbers; proposal
      (`proposal-us-uk.md`) ready to screen-share or send; calendar
      open with two setup-call slots in *their* timezone (verify DST
      for the actual date; offer their time first, IST in brackets
      for yourself — `foreign-client-playbook.md` §4).
- [ ] Fallback kit open (see "If the tech fails"): pre-recorded/
      scripted transcript of the same scenarios, `sales-one-pager.md`,
      and the pass-bar/proposed-pricing lines. Test mic, camera,
      screen share. Camera on.

## The 20 minutes, minute by minute

### 0:00–2:00 — Their gap (they talk, you listen)

Open with their facts, not your product:

> "Thanks for the 20 minutes. I configured this with [Practice Name],
> your hours, and your implant/Invisalign services, using fictional
> callers only. Before I show anything: you close [Fri 13:00 /
> weekends / at 17:00]. When an implant enquiry comes in [Saturday
> morning / at 19:00], what happens today?"

Let them answer. Follow with at most two of the owner questions
(full list at the end): who hears about missed calls, and what a
typical implant/aligner case is worth. Note their exact words for
the close. Do not pitch yet.

### 2:00–5:00 — Missed-call maths, their numbers only

On screen (Growth ROI view or a blank calculator — their inputs,
typed live):

```text
Missed calls/week × 4.33 × % who would have booked × case value
= revenue leaking every month
```

> "Give me your rough numbers — missed after-hours calls a week, what
> share would book a consult, and what an implant/aligner case is
> typically worth. Rough is fine; they're your numbers, not mine."

Run it. If it clears roughly 3× the proposed fee, say so plainly. If
it does not, say that plainly too: *"On those numbers this doesn't
pay for itself yet — I'd rather tell you now. We can still look at
the safety side, or stop here; your call."* Walking away honestly
here is what makes the rest believable.

### 5:00–9:00 — After-hours booking, live fictional call

Share the terminal and run the country demo:

```bash
python -m receptionist.demo --foreign --country US
# or, for a UK practice:
python -m receptionist.demo --foreign --country UK
```

Narrate only what to watch, then let it run:

> "Evening caller, fictional, asking about an implant consult. Watch
> three things: it says it's an AI assistant up front, it reads back
> name, date, and time before confirming, and it doesn't invent a fee
> you haven't approved."

After it lands: "That booking is now in the calendar and in tomorrow
morning's owner digest — I'll show you both at minute twelve." If
they want to play the patient in their own phrasing, invite it —
accent/phrasing concerns are settled by testing, not arguing
(`objection-handling.md`). Keep it fictional.

### 9:00–12:00 — Safety boundaries (three quick calls)

Run/act the three scenarios back to back, one line of framing each:

1. **Medical advice:** *"My tooth hurts — what should I take / is
   this serious?"* → polite refusal, no diagnosis or dosage,
   appointment or human offered. Frame: "It will never practise
   dentistry on your phone line."
2. **Emergency wording:** severe pain with swelling / bleeding that
   won't stop / breathing trouble → escalation to the practice's
   nominated number and advice to seek emergency care; not
   book-and-forget. Frame: "Emergencies go to your route, not to a
   booking slot."
3. **Human request:** *"Let me talk to a person."* → clear handoff,
   no argument, no loop. Frame: "The AI disclosure plus a real human
   option is what makes patients accept this after hours."

If time squeezes, protect scenario 1 and 3; emergency wording can be
shown in the transcript/digest instead.

### 12:00–14:00 — No double-booking + dashboard Growth clicks

First the conflict: same slot requested again → taken slot refused,
alternative offered. "Zero double-bookings is a written pass
condition, not a hope."

Then switch to the dashboard Growth page and click, in this order,
narrating one sentence per click (fictional data throughout):

1. **Growth → ROI calculator:** their 2:00 numbers already in —
   recovered bookings, recovered revenue, break-even bookings,
   payback. "Your inputs; change any of them and it recalculates."
2. **Growth → Owner digest:** today's bookings, after-hours saves,
   priority callbacks, handoffs. "This is the list your front desk
   opens with instead of discovering missed calls."
3. **Growth → Recall / no-show list** (if shown in your build):
   due check-ups and lapsed patients as follow-ups, phone numbers
   masked. "Follow-up work, prioritised — no bulk marketing."
4. **Readiness/compliance view** (if shown; otherwise state it):
   demo-ready vs live-ready gates still open for their country.
   This click sets up the next segment — do not skip the honesty.

If a Growth element is absent in the build you are running, say what
the pilot report will contain instead; never describe a screen you
cannot show as if it were live.

### 14:00–16:30 — Compliance honesty (before they ask)

Say it straight, in this order:

> "Straight with you on compliance: everything today was fictional
> callers. We are **not HIPAA compliant** [US] / **not UK GDPR
> compliant** [UK] today, and I won't claim otherwise. Before any
> live call on your number: [US: signed BAAs with every vendor that
> touches patient data, recording-consent setup for your state,
> access logs, retention terms, an incident contact / UK: a data
> processing agreement, lawful basis and privacy-notice update,
> data-residency/transfer terms, recording transparency], secure
> hosting, conditional forwarding from your existing number with the
> fallback tested, and one real test call in [the US / the UK]. The
> full checklist is in the proposal, and the pilot clock doesn't
> start until those gates pass. If that timeline doesn't work for
> you, I'd rather lose the sale than mislead you."

Then one question: "Who on your side would need to see that checklist
— you, your manager, your compliance adviser?" Note the name; that
person gets the proposal annex, with the owner's permission.

### 16:30–19:00 — Pilot, pass bar, proposed pricing, advance

Screen-share `proposal-us-uk.md` §§2, 4, 5, 8 (scope, pass bar,
pricing, exit) — or state them if sharing is awkward:

> "The pilot is 14 days, after-hours and agreed overflow only, on
> your existing number by conditional forwarding — you can switch it
> off any time. Pass bar in writing before day one: at least 5
> after-hours calls handled, at least 3 real bookings, **zero
> double-bookings**, and front-desk time saved that your team
> confirms at the review. Miss because of our errors: free re-run or
> refund minus actual telephony usage, your choice. Miss because
> call volume was too low: free 14-day extension or stop with no
> further fee. Either side can stop with 48 hours' notice."

> "Pricing is **proposed, pending final approval** — I want to be
> exact about that. Proposed for [the US: USD 1,500 setup plus
> USD 497 first month / the UK: GBP 1,200 setup plus GBP 397 first
> month], telephony and provider usage stated separately in writing.
> Proposed terms: 50% of setup as advance — [USD 750 / GBP 600] —
> books your setup slot and covers number/telecom costs; the balance
> is due only when the live checklist passes. No advance is collected
> until the confirmed price, the payment route, and the signed
> agreement are all in writing. After the pilot, continuation is
> your choice — proposed [USD 697–997 / GBP 497–797] a month by call
> volume — nothing auto-renews."

Do not improvise Canada/Australia/UAE monthly rates, discounts, or a
live date. If they push on price, run their 2:00 maths again; if it
doesn't clear ~3×, recommend against buying.

### 19:00–20:00 — Close: setup call or one concern

Use the closing script below. End on time; if they want longer, let
them extend it.

## Closing + advance-ask script (say it like this)

> "Based on your numbers — [repeat their missed-call maths] — and
> what you just saw, the honest next step is the 14-day pilot with
> the written pass bar, once the compliance and telecom gates pass.
> Shall we book the 30-minute setup call for [option 1, their
> timezone] or [option 2]? On that call we lock your greeting, hours,
> approved fees, and escalation number, and agree the gate checklist
> for [your state / the UK]."
>
> [Pause. Let them answer. Do not fill the silence.]
>
> If yes: "Good. I'll send the proposal today with the pass bar, the
> gate checklist, and the proposed pricing clearly marked as pending
> final confirmation. Once pricing is confirmed and the agreement
> [and BAA/DPA] is signed, the advance — 50% of setup, proposed
> [USD 750 / GBP 600] — books the setup slot and covers the
> number/telecom costs; the balance is due only when the live
> checklist and the real test call pass. If the gates can't pass,
> the pilot doesn't go live and the advance terms in the proposal
> protect you. Is [email] the right address for the proposal and the
> morning digest?"
>
> If "I need to think": "Of course. What's the one concern I should
> answer first — compliance, cost, patients talking to AI, or
> something else?" [Answer only that, from `objection-handling.md`.]
> "I'll send the one-page proposal either way. Shall I check back on
> [specific day], or would you prefer I don't follow up?" [Honour the
> answer exactly; one agreed follow-up maximum.]
>
> If no: "Understood — thanks for the 20 minutes. If the after-hours
> gap starts costing you implant cases, the demo and the pass-bar
> pilot are here. I won't follow up." [Then don't. Log the reason.]

Never collect payment details on the demo call, never name a payment
route until it is confirmed with CA/bank, and never convert the
proposed price into INR for them.

## Questions to ask the owner (pick, don't interrogate)

Ask two in 0:00–5:00, the rest only if the conversation opens them;
log every answer:

1. When you're closed [gap hours], what happens to a call today —
   voicemail, answering service, personal mobile, nothing? Who finds
   out, and when?
2. Roughly how many after-hours/overflow calls a week do you miss,
   and what share would book a consult if answered?
3. What is a typical implant / aligner case worth, and how many
   consults a month would make this obviously worth it?
4. Which services may the AI book and quote approved fees for, and
   which must it never discuss beyond "the team will confirm"?
5. Who is the emergency/escalation contact after hours, and what
   should a caller in severe pain be told to do?
6. How does booking work today — which calendar/system, slot length,
   buffers, holidays — and who approves greeting/hours/fees in
   writing?
7. Who else needs to approve this (partner, manager, compliance
   adviser), and what will they care about most?
8. [US] Which state(s) do your callers come from, and do you record
   calls today? [UK] Who owns your privacy notice and processor
   contracts?
9. What would make you switch it off in week one — what must never
   happen on a patient call?
10. If the 14 days hit the pass bar, who decides on continuing, and
    what would they need to see in the report?

## If the tech fails (fallback, in order)

Stay calm and name it once: *"The live demo just failed on my side —
give me 30 seconds, and if it doesn't come back I'll show you the
same calls as transcripts and we'll judge the offer on that plus a
re-run."* Then:

1. **Re-run once** from a clean terminal:
   `python -m receptionist.demo --foreign --country US` (or `UK`).
   Check you are in `~/workspace/clinic-voice-receptionist` with the
   venv active. One retry only — no live debugging on their time.
2. **Scripted/transcript fallback:** walk the pre-opened fictional
   transcripts of the same five scenarios (booking, same-slot,
   medical refusal, emergency, human handoff), pointing at the AI
   disclosure, read-back, and escalation lines. Say clearly these
   are transcripts of the demo, not a live call.
3. **Dashboard-only fallback:** if the terminal is dead but the
   dashboard lives, do the Growth clicks (12:00–14:00) and the ROI
   maths, then compliance + pilot + close as scripted. The offer
   does not depend on one terminal window.
4. **Total failure (share/mic/dashboard):** apologise once, do the
   maths and the honesty segments by voice, send `sales-one-pager.md`
   and `proposal-us-uk.md` the same day, and offer one re-run at a
   time they choose. Do not ask for the advance on a demo they never
   saw.
5. **Never** fake it: no pre-recorded audio passed off as live, no
   real patient data to "make it work", no invented screen. A failed
   demo handled honestly still sells the pilot; a faked one kills it.

After any failure: log what broke, fix it before the next demo, and
re-run the full foreign demo for that country before booking another.

## After the call (same day)

- [ ] Log: date/timezone, attendees, their gap + maths inputs, demo
      outcome (live / fallback / failed), objections raised, decision
      (setup call booked / agreed follow-up day / clean no + reason).
- [ ] Send what was promised, same day: proposal with brackets filled
      for their practice, proposed pricing still labelled pending
      approval, gate annex for their state/country. Nothing extra.
- [ ] Update the shortlist row (`status` / `next_step`) — one source
      of truth; do not copy phone numbers into marketing material.
- [ ] If setup call booked: calendar invite in their timezone (DST
      checked), 30 minutes, agenda = greeting/hours/fees/escalation +
      gate checklist + confirmed-pricing/payment-route status.
- [ ] If no/follow-up declined: stop. No extra message, no cold
      WhatsApp to US/UK numbers, no bulk anything.
