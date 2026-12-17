/* Careluma web-demo conversation engine.
 *
 * A small, deterministic state machine that mirrors the real
 * receptionist's flow: intent detection first, entity extraction,
 * slot-filling with validation, interruption handling (FAQ questions
 * mid-booking), corrections, an explicit confirmation summary before
 * anything is "booked", and cancel/reschedule paths.
 *
 * It is deliberately framework-free and side-effect-free so it can be
 * unit-tested in Node (scripts/demo_engine_test.mjs) and run in the
 * browser unchanged. The live product runs the same flow server-side
 * against the practice's real diary; this demo uses a fictional
 * practice and stores nothing.
 */
(function (global) {
  'use strict';

  var PRACTICE = {
    name: 'BrightSmile Dental',
    doctor: 'Dr. Lee',
    hours: 'Monday to Saturday, 9 AM to 7 PM',
    address: '12 Maple Street, with parking behind the practice',
    slots: ['10:30 AM', '2:00 PM'],
    prices: {
      cleaning: 'A cleaning and check-up is $120',
      implant: 'Implants are quoted after a consultation — the consult itself is $75, credited toward treatment',
      aligner: 'Aligner treatment is quoted after a consultation — the consult itself is $75, credited toward treatment',
      whitening: 'Professional whitening is $299',
      filling: 'Fillings start at $150, depending on size and material',
      general: 'A cleaning and check-up is $120. Implants, aligners and larger treatments are quoted after a consultation'
    }
  };

  var REASONS = [
    [/clean|hygien|scale/, 'cleaning'],
    [/implant/, 'implant consult'],
    [/aligner|invisalign|brace|straighten/, 'aligner consult'],
    [/whiten/, 'whitening'],
    [/filling|cavity/, 'filling'],
    [/root canal/, 'root canal assessment'],
    [/extract|wisdom/, 'extraction assessment'],
    [/pain|ache|hurt|swell|broken|chipped|sensitive/, 'dental pain assessment'],
    [/check|exam|consult/, 'check-up']
  ];

  function createSession() {
    return {
      state: 'idle', // idle|name|phone|reason|slot|confirm|cancel_confirm
      flow: null, // booking|cancel|reschedule
      data: {}, // name, phone, reason, slot, day
      booking: null, // last confirmed booking in this demo session
      attempts: 0
    };
  }

  function extractPhone(text) {
    var m = text.match(/\+?[\d][\d\s\-()]{5,}\d/);
    if (!m) return null;
    var digits = m[0].replace(/\D/g, '');
    if (digits.length < 7 || digits.length > 15) return null;
    return m[0].trim();
  }

  function extractName(text) {
    var m = text.match(/(?:my name is|i am|i'm|this is|name is)\s+([a-zA-Z][a-zA-Z'’\-]*(?:\s+[a-zA-Z][a-zA-Z'’\-]*){0,2})/i);
    if (m) return titleCase(m[1].replace(/\s+(and|my|phone|number).*$/i, '').trim());
    return null;
  }

  function titleCase(s) {
    return s.replace(/\b\w/g, function (c) { return c.toUpperCase(); });
  }

  function validName(text) {
    var t = text.trim();
    if (t.length < 2 || t.length > 40) return null;
    if (!/^[a-zA-Z][a-zA-Z'’\-\s]*$/.test(t)) return null;
    if (t.split(/\s+/).length > 4) return null;
    if (/^(yes|no|ok|okay|sure|hello|hi|thanks|thank you)$/i.test(t)) return null;
    return titleCase(t);
  }

  function extractReason(t) {
    for (var i = 0; i < REASONS.length; i++) {
      if (REASONS[i][0].test(t)) return REASONS[i][1];
    }
    return null;
  }

  function extractSlot(t) {
    if (/10[:. ]?30|morning|first|earlier/.test(t)) return PRACTICE.slots[0];
    if (/\b2\s*(pm|:|\b)|2[:. ]?00|afternoon|second|later/.test(t)) return PRACTICE.slots[1];
    return null;
  }

  function extractDay(t) {
    if (/today/.test(t)) return 'today';
    if (/tomorrow/.test(t)) return 'tomorrow';
    var m = t.match(/(monday|tuesday|wednesday|thursday|friday|saturday)/);
    if (m) return 'on ' + titleCase(m[1]);
    return null;
  }

  function detectIntent(t) {
    if (/chest pain|can'?t breathe|cannot breathe|bleeding heavily|unconscious|collapsed|heart attack/.test(t)) return 'medical_emergency';
    if (/\b(human|real person|someone real|operator|receptionist please|talk to (a|someone))\b/.test(t)) return 'human';
    if (/^(restart|start over|reset|begin again)\b/.test(t)) return 'restart';
    if (/\b(cancel)\b/.test(t)) return 'cancel';
    if (/\b(reschedule|move my|change my appointment|different time)\b/.test(t)) return 'reschedule';
    if (/how much|price|cost|fee|charge/.test(t)) return 'price';
    if (/hour|open|close|when are you/.test(t)) return 'hours';
    if (/where|address|located|location|parking|directions/.test(t)) return 'location';
    if (/insurance|in[- ]network|coverage/.test(t)) return 'insurance';
    if (/what (do you|services)|services|treatments/.test(t)) return 'services';
    if (/book|appointment|schedule|come in|see (the )?(dentist|doctor)|cleaning|check|implant|aligner|whiten|filling|pain|ache|hurt|swell|broken|chipped/.test(t)) return 'book';
    if (/^(hi|hello|hey|good (morning|afternoon|evening))\b/.test(t)) return 'greet';
    if (/thank|thanks|great|perfect|awesome/.test(t)) return 'thanks';
    if (/^(bye|goodbye|that'?s all|nothing else|no thanks|no thank you)\b/.test(t)) return 'bye';
    if (/help|what can you do|options/.test(t)) return 'help';
    return null;
  }

  function faqAnswer(intent, t) {
    if (intent === 'price') {
      var r = extractReason(t);
      var key = r && PRACTICE.prices[r.split(' ')[0]] ? r.split(' ')[0] : 'general';
      return PRACTICE.prices[key] + ' at this demo practice. In a live pilot, prices come from the practice’s own list — never invented.';
    }
    if (intent === 'hours') return 'We’re open ' + PRACTICE.hours + '. After hours, I still answer and can book you in.';
    if (intent === 'location') return 'We’re at ' + PRACTICE.address + '.';
    if (intent === 'insurance') return 'In a live pilot I’d answer from the practice’s accepted-insurance list and take your details for the team to verify. I never guess coverage.';
    if (intent === 'services') return 'Cleanings and check-ups, implants, aligners, whitening, fillings and urgent pain assessments. Would you like me to book a visit?';
    return null;
  }

  function promptFor(session) {
    switch (session.state) {
      case 'name': return 'May I have your full name?';
      case 'phone': return 'What is the best mobile number for reminders?';
      case 'reason': return 'What would you like to come in for — cleaning, check-up, implant or aligner consult, or something else?';
      case 'slot': return 'I have ' + (session.data.day || 'tomorrow') + ' at ' + PRACTICE.slots[0] + ' or ' + PRACTICE.slots[1] + ' with ' + PRACTICE.doctor + '. Which works better?';
      case 'confirm': return summary(session) + ' Shall I confirm it?';
      default: return 'How can I help — book, cancel, reschedule, or a question about the practice?';
    }
  }

  function summary(session) {
    var d = session.data;
    return 'Let me check: ' + d.name + ', ' + d.reason + ' with ' + PRACTICE.doctor +
      ' ' + (d.day || 'tomorrow') + ' at ' + d.slot + ', reminders to ' + d.phone + '.';
  }

  function nextMissing(session) {
    var d = session.data;
    if (!d.name) return 'name';
    if (!d.phone) return 'phone';
    if (session.flow === 'booking' && !d.reason) return 'reason';
    if (session.flow === 'booking' && !d.slot) return 'slot';
    return null;
  }

  function advance(session, replies) {
    var missing = nextMissing(session);
    if (missing) {
      session.state = missing;
      replies.push(promptFor(session));
      return;
    }
    if (session.flow === 'booking') {
      session.state = 'confirm';
      replies.push(promptFor(session));
    } else if (session.flow === 'cancel' || session.flow === 'reschedule') {
      if (session.booking && session.booking.name.toLowerCase() === session.data.name.toLowerCase()) {
        session.state = 'cancel_confirm';
        replies.push('I found your ' + session.booking.reason + ' appointment ' +
          (session.booking.day || 'tomorrow') + ' at ' + session.booking.slot +
          '. Shall I ' + (session.flow === 'cancel' ? 'cancel' : 'move') + ' it?');
      } else {
        session.state = 'idle'; session.flow = null;
        replies.push('I don’t have a booking under that name in this demo session. In a live pilot I’d search the practice diary by your number. Would you like to book a new appointment?');
      }
    }
  }

  function startFlow(session, flow, t, raw, replies) {
    session.flow = flow;
    session.data = {};
    var name = extractName(raw); if (name) session.data.name = name;
    var phone = extractPhone(raw); if (phone) session.data.phone = phone;
    if (flow === 'booking') {
      var reason = extractReason(t); if (reason) session.data.reason = reason;
      var slot = extractSlot(t); if (slot) session.data.slot = slot;
      var day = extractDay(t); if (day) session.data.day = day;
    }
    advance(session, replies);
  }

  function handle(session, rawInput) {
    var raw = String(rawInput || '').trim();
    var replies = [];
    if (!raw) return ['Sorry, I didn’t catch that. ' + promptFor(session)];
    var t = raw.toLowerCase();
    var intent = detectIntent(t);

    // --- global intents that always win ---
    if (intent === 'medical_emergency') {
      return ['That sounds like a medical emergency. Please call your local emergency number now — 911 in the US, 999 in the UK. I’m also alerting the practice team.'];
    }
    if (intent === 'human') {
      return ['Of course — in a live pilot I’d transfer you to the front desk, or take your number for a callback if they’re with a patient. In this demo, I can still book, cancel or answer questions.'];
    }
    if (intent === 'restart') {
      var keep = session.booking;
      Object.assign(session, createSession());
      session.booking = keep;
      return ['No problem, starting fresh. How can I help — book, cancel, reschedule, or a question?'];
    }

    // --- corrections mid-flow ---
    var correctedName = extractName(raw);
    if (session.state !== 'idle' && correctedName && /(actually|sorry|correction|change|my name is)/.test(t)) {
      session.data.name = correctedName;
      replies.push('Updated — thank you, ' + correctedName + '.');
      replies.push(promptFor(session));
      return replies;
    }
    var correctedPhone = extractPhone(raw);
    if (session.state !== 'idle' && session.state !== 'phone' && correctedPhone && /(actually|change|wrong|instead|number is)/.test(t)) {
      session.data.phone = correctedPhone;
      replies.push('Updated your number to ' + correctedPhone + '.');
      replies.push(promptFor(session));
      return replies;
    }

    // --- FAQ interruptions: answer, then resume the flow ---
    if (['price', 'hours', 'location', 'insurance', 'services'].indexOf(intent) !== -1) {
      replies.push(faqAnswer(intent, t));
      if (session.state !== 'idle') replies.push('Back to your ' + (session.flow || 'booking') + ': ' + promptFor(session));
      else if (intent !== 'services') replies.push('Would you like me to book an appointment?');
      return replies;
    }

    // --- confirmation states ---
    if (session.state === 'confirm') {
      if (/^(yes|yeah|yep|sure|ok|okay|confirm|correct|that'?s right|please do)\b/.test(t)) {
        session.booking = Object.assign({}, session.data);
        var b = session.booking;
        session.state = 'idle'; session.flow = null; session.data = {};
        return ['Done! ' + b.name + ', your ' + b.reason + ' appointment is booked for ' +
          (b.day || 'tomorrow') + ' at ' + b.slot + ' with ' + PRACTICE.doctor +
          '. A reminder will be sent to ' + b.phone + ' the day before. Anything else?'];
      }
      if (/^(no|nope|wrong|change|different)\b/.test(t)) {
        session.state = 'slot'; session.data.slot = null;
        return ['No problem — let’s change it. ' + promptFor(session)];
      }
      return ['Just to confirm before I book it: ' + summary(session) + ' Yes or no?'];
    }
    if (session.state === 'cancel_confirm') {
      if (/^(yes|yeah|yep|sure|ok|okay|confirm|please do)\b/.test(t)) {
        var wasReschedule = session.flow === 'reschedule';
        var old = session.booking;
        session.booking = null; session.state = 'idle'; session.flow = null;
        if (wasReschedule) {
          session.flow = 'booking';
          session.data = { name: old.name, phone: old.phone, reason: old.reason };
          replies.push('Cancelled the old slot. Let’s pick a new one.');
          advance(session, replies);
          return replies;
        }
        return ['Done — your appointment is cancelled, and a confirmation would be sent to ' + old.phone + '. Anything else?'];
      }
      if (/^(no|nope|keep|don'?t)\b/.test(t)) {
        session.state = 'idle'; session.flow = null;
        return ['Okay, I’ll leave your appointment as it is. Anything else?'];
      }
      return ['Shall I go ahead? Yes or no?'];
    }

    // --- starting a flow from idle (or switching flow) ---
    if (intent === 'cancel' || intent === 'reschedule') {
      replies.push(intent === 'cancel' ? 'I can cancel that for you.' : 'I can move that for you.');
      startFlow(session, intent, t, raw, replies);
      return replies;
    }
    if (session.state === 'idle' && intent === 'book') {
      if (/severe|swelling|broken|knocked out|unbearable/.test(t)) {
        replies.push('I’m sorry you’re in pain — that needs urgent attention. I’ll look for the next urgent slot.');
        session.flow = 'booking';
        session.data = { reason: 'urgent dental pain assessment', day: 'today', slot: PRACTICE.slots[1] };
        advance(session, replies);
        return replies;
      }
      replies.push('Of course.');
      startFlow(session, 'booking', t, raw, replies);
      return replies;
    }

    // --- slot filling ---
    if (session.state === 'name') {
      var name = extractName(raw) || validName(raw);
      if (!name) {
        session.attempts++;
        return [session.attempts > 1
          ? 'I still didn’t catch a name — could you say it like “My name is Alex Smith”?'
          : 'Sorry, I didn’t catch that as a name. May I have your full name?'];
      }
      session.attempts = 0;
      session.data.name = name;
      // The same utterance may also carry a phone/reason/slot.
      var ph = extractPhone(raw); if (ph && !session.data.phone) session.data.phone = ph;
      advance(session, replies);
      return replies;
    }
    if (session.state === 'phone') {
      var phone = extractPhone(raw);
      if (!phone) {
        session.attempts++;
        return ['That number doesn’t look complete — could you share your full mobile number, with area code?'];
      }
      session.attempts = 0;
      session.data.phone = phone;
      advance(session, replies);
      return replies;
    }
    if (session.state === 'reason') {
      session.data.reason = extractReason(t) || raw.trim().toLowerCase();
      var day2 = extractDay(t); if (day2) session.data.day = day2;
      var slot2 = extractSlot(t); if (slot2) session.data.slot = slot2;
      advance(session, replies);
      return replies;
    }
    if (session.state === 'slot') {
      var slot = extractSlot(t);
      if (!slot) return ['I have ' + (session.data.day || 'tomorrow') + ' at ' + PRACTICE.slots[0] + ' or ' + PRACTICE.slots[1] + ' — which one shall I book?'];
      session.data.slot = slot;
      var day3 = extractDay(t); if (day3) session.data.day = day3;
      advance(session, replies);
      return replies;
    }

    // --- idle small talk / fallback ---
    if (intent === 'greet') return ['Hello! I can book, cancel or reschedule appointments, and answer questions about hours, prices and directions. How can I help?'];
    if (intent === 'thanks') return ['You’re welcome! Anything else I can help with?'];
    if (intent === 'bye') return ['Goodbye, and thank you for calling ' + PRACTICE.name + '.'];
    if (intent === 'help') return ['Try: “Book a cleaning tomorrow”, “How much is an implant consult?”, “What are your hours?”, or “Cancel my appointment”.'];
    if (/^(yes|yeah|sure|ok|okay)\b/.test(t) && session.state === 'idle') {
      replies.push('Great.');
      startFlow(session, 'booking', t, raw, replies);
      return replies;
    }
    return ['I can help with booking, cancelling, rescheduling, hours, prices and directions. Try: “I want to book a cleaning tomorrow.”'];
  }

  var api = { createSession: createSession, handle: handle, PRACTICE: PRACTICE };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.CarelumaDemo = api;
})(typeof window !== 'undefined' ? window : globalThis);
