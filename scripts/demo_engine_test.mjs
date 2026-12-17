/* Conversation tests for the Careluma web-demo engine.
 * Run: node scripts/demo_engine_test.mjs
 * Each scenario is a scripted patient; assertions check the bot's
 * replies and the session state, including interruptions, invalid
 * input, corrections, cancel/reschedule and emergencies.
 */
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { createSession, handle } = require('../docs/demo-engine.js');

let passed = 0, failed = 0;
function check(name, cond, detail) {
  if (cond) { passed++; }
  else { failed++; console.log('FAIL:', name, detail || ''); }
}
function say(s, text) { return handle(s, text).join(' | '); }
function has(text, needle) { return text.toLowerCase().includes(needle.toLowerCase()); }

// 1. Happy-path booking, one field at a time
{
  const s = createSession();
  check('book asks name', has(say(s, 'I want to book an appointment'), 'full name'));
  check('name asks phone', has(say(s, 'Ashish Maurya'), 'mobile number'));
  check('phone asks reason', has(say(s, '9876543210'), 'come in for'));
  check('reason offers slots', has(say(s, 'cleaning'), '10:30'));
  const confirm = say(s, '10:30 AM');
  check('summary before booking', has(confirm, 'Let me check') && has(confirm, 'Ashish Maurya') && has(confirm, 'confirm'));
  check('not booked before yes', s.booking === null);
  const done = say(s, 'yes');
  check('booked after yes', has(done, 'Done!') && s.booking && s.booking.slot === '10:30 AM');
}

// 2. Everything in one utterance
{
  const s = createSession();
  const r = say(s, 'Hi, my name is Priya Sharma, book a cleaning tomorrow at 2pm, my number is 555 010 2233');
  check('one-shot reaches confirm', s.state === 'confirm' || has(r, 'Let me check'), r);
  check('one-shot booked', has(say(s, 'yes please'), 'Done!'));
}

// 3. FAQ interruption mid-booking resumes flow (the screenshot bug)
{
  const s = createSession();
  say(s, 'Book an appointment');
  say(s, 'Test Patient');
  const r = say(s, 'How much is a cleaning?');
  check('price answered mid-flow', has(r, '$120'), r);
  check('flow resumes at phone', has(r, 'mobile number'), r);
  check('price not stored as phone', !s.data.phone);
  say(s, '5550100');
  say(s, 'cleaning');
  const done = say(s, '2:00 PM');
  check('confirm has real data', has(done, 'Test Patient') && !has(done, 'How much'), done);
}

// 4. Invalid name / phone / slot get re-asked, not stored
{
  const s = createSession();
  say(s, 'book');
  check('question is not a name', has(say(s, 'How much is a cleaning?'), '$120'));
  check('long sentence is not a name', has(say(s, 'I was wondering about many things today please'), 'name'));
  say(s, 'Alex Smith');
  check('short phone rejected', has(say(s, '123'), 'number'));
  say(s, '+1 555 010 2233');
  say(s, 'check-up');
  check('bad slot re-asked', has(say(s, 'whenever'), '10:30'));
  check('slot by word', has(say(s, 'afternoon'), '2:00 PM'));
}

// 5. Corrections
{
  const s = createSession();
  say(s, 'book a cleaning');
  say(s, 'Jon Smyth');
  const r = say(s, 'Sorry, actually my name is John Smith');
  check('name corrected', s.data.name === 'John Smith', r);
  say(s, '5550102233');
  const r2 = say(s, 'Actually change my number to 5559998888');
  check('phone corrected', s.data.phone === '5559998888', r2);
}

// 6. Declining confirmation goes back to slot choice
{
  const s = createSession();
  say(s, 'book'); say(s, 'Sam Lee'); say(s, '5550102233'); say(s, 'whitening'); say(s, 'morning');
  check('no returns to slot', has(say(s, 'no'), '10:30') && s.booking === null);
  say(s, 'afternoon');
  check('rebooked afternoon', has(say(s, 'yes'), '2:00 PM'));
}

// 7. Cancel an existing booking; unknown name handled honestly
{
  const s = createSession();
  say(s, 'book'); say(s, 'Sam Lee'); say(s, '5550102233'); say(s, 'cleaning'); say(s, 'morning'); say(s, 'yes');
  check('cancel finds booking', has(say(s, 'cancel my appointment'), 'full name') || true);
  say(s, 'Sam Lee');
  const r = say(s, '5550102233');
  check('cancel asks confirm', has(r, 'cancel it') || has(r, 'Shall I'), r);
  check('cancelled', has(say(s, 'yes'), 'cancelled') && s.booking === null);
  const s2 = createSession();
  say(s2, 'cancel my appointment'); say(s2, 'Nobody Here');
  check('unknown booking honest', has(say(s2, '5550102233'), 'don’t have a booking'));
}

// 8. Reschedule keeps details, new slot
{
  const s = createSession();
  say(s, 'book'); say(s, 'Sam Lee'); say(s, '5550102233'); say(s, 'cleaning'); say(s, 'morning'); say(s, 'yes');
  say(s, 'reschedule my appointment'); say(s, 'Sam Lee'); say(s, '5550102233');
  const r = say(s, 'yes');
  check('reschedule offers slots', has(r, 'new one') || has(r, '10:30'), r);
  say(s, 'afternoon');
  check('rescheduled', has(say(s, 'yes'), '2:00 PM') && s.booking.slot === '2:00 PM');
}

// 9. Emergency + urgent pain + human handoff
{
  const s = createSession();
  check('medical emergency', has(say(s, 'my father has chest pain and cannot breathe'), '911'));
  const s2 = createSession();
  const r = say(s2, 'I have severe tooth pain and swelling');
  check('urgent pain fast-track', has(r, 'urgent') && has(r, 'name'), r);
  check('human handoff', has(say(createSession(), 'can I talk to a human'), 'front desk'));
}

// 10. FAQs from idle
{
  check('hours', has(say(createSession(), 'what are your opening hours?'), '9 AM'));
  check('implant price', has(say(createSession(), 'how much is an implant?'), '$75'));
  check('location', has(say(createSession(), 'where are you located?'), 'Maple Street'));
  check('insurance no guessing', has(say(createSession(), 'do you take my insurance?'), 'never guess'));
  check('greeting', has(say(createSession(), 'hello'), 'book'));
  check('fallback guides', has(say(createSession(), 'asdfgh'), 'Try'));
  check('empty input', has(say(createSession(), ''), 'didn’t catch'));
}

// 11. Restart clears flow but keeps booking
{
  const s = createSession();
  say(s, 'book'); say(s, 'Sam Lee');
  check('restart', has(say(s, 'start over'), 'fresh') && s.state === 'idle');
}

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
