/** Booking-form validation, mirroring the backend rules
 * (receptionist/booking_service.py) so the user hears about a bad
 * slot before the round-trip. The server is still the source of
 * truth — it re-validates everything, including double-bookings,
 * which only the server can see. */

export interface BookingInput {
  patient_name: string;
  phone: string;
  doctor: string;
  reason: string;
  date: string; // YYYY-MM-DD
  time: string; // HH:MM
}

export interface ClinicRules {
  work_start: string;
  work_end: string;
  working_days: number[];
  slot_minutes: number;
  doctors: { name: string }[];
}

export function cleanPhone(value: string): string {
  return value.replace(/[\s\-()]/g, "").replace(/^\+/, "");
}

export function validateBooking(
  input: BookingInput,
  rules: ClinicRules,
  now: Date = new Date(),
): string[] {
  const errors: string[] = [];
  if (!input.patient_name.trim()) {
    errors.push("Patient name is required.");
  }
  const digits = cleanPhone(input.phone);
  if (!/^\d{10,15}$/.test(digits)) {
    errors.push("Phone must be 10–15 digits.");
  }
  if (!input.doctor.trim()) {
    errors.push("Choose a doctor.");
  } else if (!rules.doctors.some((d) => d.name === input.doctor)) {
    errors.push(`Unknown doctor ${input.doctor}.`);
  }
  if (!input.date || !input.time) {
    errors.push("Choose a date and a time.");
    return errors;
  }
  const start = new Date(`${input.date}T${input.time}:00`);
  if (Number.isNaN(start.getTime())) {
    errors.push("That date and time do not make sense.");
    return errors;
  }
  if (start < now) {
    errors.push("That time is in the past.");
  }
  // Weekday in the clinic's local calendar. The date/time inputs
  // are clinic-local by construction (the form labels say so), so
  // the browser's local weekday is the right one to check only
  // when the browser is in the clinic timezone; the server
  // re-checks with the clinic timezone and is authoritative.
  const weekday = (start.getDay() + 6) % 7; // JS Sunday=0 -> Mon=0
  if (!rules.working_days.includes(weekday)) {
    errors.push("The clinic is closed on that day.");
  }
  const [startH, startM] = rules.work_start.split(":").map(Number);
  const [endH, endM] = rules.work_end.split(":").map(Number);
  const [h, m] = input.time.split(":").map(Number);
  const startMinutes = h * 60 + m;
  const endMinutes = startMinutes + rules.slot_minutes;
  if (
    startMinutes < startH * 60 + startM ||
    endMinutes > endH * 60 + endM
  ) {
    errors.push(
      `That time is outside clinic hours (${rules.work_start}–${rules.work_end}).`,
    );
  }
  return errors;
}

/** Combine the date + time inputs into the ISO string the API
 * expects (naive clinic-local time — the backend reads it as
 * clinic-local, never as UTC). */
export function bookingStartIso(input: BookingInput): string {
  return `${input.date}T${input.time}:00`;
}
