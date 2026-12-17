/** Types for the FastAPI backend (receptionist/app.py). Field names
 * match the JSON the API returns, so no mapping layer is needed. */

import type { CountryCode, PricingStatus } from "./country-presets";

export type { CountryCode, PricingStatus };

export interface Doctor {
  name: string;
  specialty: string;
}

export interface ClinicSettings {
  clinic_id: number;
  name: string;
  phone: string;
  address: string;
  hours: string;
  consultation_fee: string;
  doctors: Doctor[];
  services: string[];
  slot_minutes: number;
  work_start: string;
  work_end: string;
  working_days: number[];
  timezone: string;
  plivo_number: string | null;
  subscription_active: boolean;
  /** Step 4 (Razorpay): "active" once a verified subscription is
   * live; "past_due" after a failed payment (7-day grace);
   * "created" while a checkout is awaiting payment; "cancelled" /
   * "expired" when the subscription ends; "not_configured" until
   * Razorpay is wired. The dashboard shows this honestly, never a
   * faked paid status. */
  subscription_status:
    | "active"
    | "past_due"
    | "cancelled"
    | "expired"
    | "created"
    | "not_configured";
  subscription_id: string | null;
  current_period_end: string | null;
  grace_until: string | null;
  past_due_since: string | null;
}

/** One stored Razorpay webhook event (the billing dashboard's
 * payment/invoice history). */
export interface BillingEvent {
  id: number;
  event_id: string;
  event_type: string;
  subscription_id: string | null;
  created_at: string;
}

/** GET /api/billing (owner only). */
export interface BillingInfo {
  configured: boolean;
  billing_enforced: boolean;
  plan_name: string;
  plan_amount_paise: number;
  plan_interval: string;
  setup_fee_paise: number;
  currency: string;
  status: ClinicSettings["subscription_status"];
  subscription_active: boolean;
  subscription_id: string | null;
  current_period_end: string | null;
  grace_until: string | null;
  past_due_since: string | null;
  grace_days: number;
  events: BillingEvent[];
}

export interface Appointment {
  id: number;
  patient_name: string;
  phone: string;
  doctor: string;
  reason: string;
  start: string;
  end: string;
  status: "booked" | "cancelled";
}

export interface CallLog {
  id: number;
  caller_phone: string;
  transcript: { role?: string; text?: string; speaker?: string }[] | unknown;
  outcome: string;
  created_at: string;
}

export interface AuditEntry {
  id: number;
  clinic_id: number | null;
  actor: string;
  action: string;
  entity_type: string;
  entity_id: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface ClinicUser {
  id: number;
  email: string;
  role: "owner" | "doctor" | "receptionist";
  is_active: boolean;
}

export interface Me {
  id: number;
  email: string;
  role: "owner" | "doctor" | "receptionist";
  clinic_id: number;
}

/* ------------------------------------------------------------------ */
/* v2 growth / readiness / demo (backend coordinator's new routes).    */
/* Field names are kept exactly as the API names them. The API client  */
/* normalises a few shape variations (flat vs nested ROI, string vs    */
/* object actions, map vs list recall segments) into these types, so   */
/* components can rely on one shape.                                   */
/* ------------------------------------------------------------------ */

/** Inputs for GET /api/growth/roi. `booking_conversion_rate` is a
 * 0–1 fraction (0.3 = 30%); the UI collects a percent and converts.
 * Money fields are in the selected country's currency. The legacy
 * `*_inr` fields are still accepted by the API client (translated
 * to the new names) so older callers keep working. */
export interface GrowthRoiParams {
  country?: CountryCode;
  missed_calls_per_day?: number;
  booking_conversion_rate?: number;
  average_value?: number;
  working_days_per_month?: number;
  monthly_fee?: number;
  setup_fee?: number;
  /** Legacy India-only names, translated by the API client. */
  average_value_inr?: number;
  monthly_fee_inr?: number;
  setup_fee_inr?: number;
}

export interface GrowthRoiInputs {
  country: CountryCode;
  currency: string;
  currency_symbol: string;
  missed_calls_per_day: number;
  booking_conversion_rate: number;
  average_value: number;
  working_days_per_month: number;
  monthly_fee: number;
  setup_fee: number;
  /** Legacy mirrors, present when the backend still sends them. */
  average_value_inr?: number;
  monthly_fee_inr?: number;
  setup_fee_inr?: number;
}

/** Pricing as the backend reports it. Foreign pricing is
 * "proposed_pending_approval" until Ashish approves it; only
 * India is "approved". The UI must label it that way. */
export interface ProposedPricing {
  setup_fee: number;
  first_month_fee: number;
  currency: string;
  status: PricingStatus | (string & {});
}

export interface GrowthRoiOutputs {
  recovered_bookings_per_month: number;
  /** In the selected country's currency. */
  recovered_revenue: number;
  net_gain: number;
  /** Legacy INR mirrors of the two fields above (same numbers). */
  recovered_revenue_inr: number;
  net_gain_inr: number;
  /** Null when the estimate never pays back (net gain ≤ 0). */
  payback_days: number | null;
  break_even_bookings_per_month: number;
  /** Optional extras the backend may add; shown only when present. */
  missed_calls_per_month?: number;
  total_first_month_cost_inr?: number;
  first_month_net_gain?: number;
  first_month_net_gain_inr?: number;
  roi_multiple?: number | null;
  explanation?: string;
}

export interface GrowthRoi {
  country: CountryCode;
  currency: string;
  currency_symbol: string;
  pricing_status: PricingStatus | (string & {});
  proposed_pricing?: ProposedPricing;
  inputs: GrowthRoiInputs;
  outputs: GrowthRoiOutputs;
}

export interface OwnerDigestAction {
  title: string;
  detail?: string;
  priority?: string;
}

export interface RecallSegment {
  name: string;
  count: number;
  detail?: string;
}

export interface PriorityCallback {
  patient_name?: string;
  name?: string;
  /** Already masked by the backend (caller_phone_masked). */
  phone?: string;
  reason?: string;
  reasons?: string[];
  priority?: string;
  level?: string;
  score?: number;
  outcome?: string;
  summary?: string;
  due_at?: string;
  created_at?: string;
  [key: string]: unknown;
}

export interface NoShowRisk {
  patient_name?: string;
  name?: string;
  doctor?: string;
  start?: string;
  risk?: string;
  level?: string;
  score?: number;
  reason?: string;
  reasons?: string[];
  recommended_action?: string;
  phone_masked?: string;
  [key: string]: unknown;
}

/** GET /api/growth/owner-digest. Counts are keyed by the backend
 * (e.g. appointments_today); the UI humanises the keys. */
export interface OwnerDigest {
  counts: Record<string, number>;
  estimated_revenue_protected_inr: number;
  top_actions: OwnerDigestAction[];
  recall_segments: RecallSegment[];
  priority_callbacks: PriorityCallback[];
  no_show_risks: NoShowRisk[];
  demo_mode?: boolean;
  generated_at?: string;
  summary?: string;
  date?: string;
  clinic_name?: string;
  average_value_inr?: number;
  call_outcomes?: Record<string, number>;
}

export type ReadinessStatus =
  | "pass"
  | "passed"
  | "ok"
  | "ready"
  | "warn"
  | "warning"
  | "fail"
  | "failed"
  | "blocked"
  | "pending"
  | "not_configured"
  | (string & {});

export interface ReadinessCheck {
  key: string;
  label: string;
  status: ReadinessStatus;
  detail: string;
}

/** GET /api/readiness, and GET /api/compliance/readiness?country=
 * for the foreign-first compliance view. `summary` is normalised
 * to a string by the API client even if the backend sends counts. */
export interface Readiness {
  checks: ReadinessCheck[];
  summary?: string;
  /** True when only a demo can be shown (backend: demo_ready and
   * not live_ready), or the backend's own demo_mode flag. */
  demo_mode: boolean;
  demo_ready?: boolean;
  live_ready: boolean;
  next_live_gates?: string[];
  database_backend?: string;
  /** Compliance route only: country, regime (e.g. "HIPAA / BAA"),
   * what blocks going live, what to do next, and the honest
   * demo-vs-live disclaimer. Shown only when the backend sends it. */
  country?: CountryCode;
  regime?: string;
  blockers?: string[];
  next_actions?: string[];
  disclaimer?: string;
}

export interface DemoScenario {
  id?: string;
  key?: string;
  title: string;
  description?: string;
  language?: string;
  expected_outcome?: string;
  proof_points?: string[];
  [key: string]: unknown;
}

/** GET /api/demo/scenarios, optionally ?country=US|UK|… for
 * locale-appropriate scripted scenarios (demo data, never PHI). */
export interface DemoScenarios {
  scenarios: DemoScenario[];
  demo_mode?: boolean;
  country?: CountryCode;
  locale?: Record<string, unknown>;
}

/** Human-readable weekday names, Monday-first (Python weekday()). */
export const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

/** A short, honest list of timezones clinics actually use. The
 * backend accepts any IANA name; the settings form offers these
 * first and a free-text field for anything else. */
export const COMMON_TIMEZONES = [
  "Asia/Kolkata",
  "Asia/Dhaka",
  "Asia/Kathmandu",
  "Asia/Dubai",
  "Asia/Singapore",
  "UTC",
];
