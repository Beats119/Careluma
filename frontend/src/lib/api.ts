/**
 * API client for the browser. Every call goes to the same-origin
 * Next.js route handlers under /api/backend/*, which proxy to the
 * FastAPI backend and attach the httpOnly session cookie — the
 * access token is never visible to JavaScript (and therefore never
 * to a third-party script). On a 401 the client asks the refresh
 * route handler for a new access token once and retries the call.
 */

import {
  getCountryPreset,
  isCountryCode,
  type CountryCode,
} from "./country-presets";
import type {
  Appointment,
  AuditEntry,
  BillingInfo,
  CallLog,
  ClinicSettings,
  ClinicUser,
  DemoScenario,
  DemoScenarios,
  GrowthRoi,
  GrowthRoiInputs,
  GrowthRoiOutputs,
  GrowthRoiParams,
  Me,
  NoShowRisk,
  OwnerDigest,
  PriorityCallback,
  ProposedPricing,
  Readiness,
  RecallSegment,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function refreshSession(): Promise<boolean> {
  try {
    const res = await fetch("/api/auth/refresh", { method: "POST" });
    return res.ok;
  } catch {
    return false;
  }
}

async function readError(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data?.detail === "string") return data.detail;
    if (typeof data?.error === "string") return data.error;
  } catch {
    // Fall through to the status text.
  }
  return res.statusText || `Request failed (${res.status}).`;
}

export async function apiFetch(
  path: string,
  init?: RequestInit,
): Promise<Response> {
  let res = await fetch(`/api/backend${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (res.status === 401 && (await refreshSession())) {
    res = await fetch(`/api/backend${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
    });
  }
  return res;
}

async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(path, init);
  if (!res.ok) throw new ApiError(res.status, await readError(res));
  return res.json() as Promise<T>;
}

/* ------------------------------------------------------------------ */
/* v2 growth/readiness/demo normalisers. The backend routes are new;   */
/* tolerate flat-vs-nested and string-vs-object variations so the UI   */
/* keeps working if the exact envelope shifts, without inventing data: */
/* missing numbers become 0 / null and are labelled as estimates.      */
/* ------------------------------------------------------------------ */

type Raw = Record<string, unknown>;

function asRecord(value: unknown): Raw {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Raw)
    : {};
}

function num(value: unknown, fallback = 0): number {
  const n = typeof value === "string" ? Number(value) : value;
  return typeof n === "number" && Number.isFinite(n) ? n : fallback;
}

function numOrNull(value: unknown): number | null {
  if (value === null || value === undefined) return null;
  const n = typeof value === "string" ? Number(value) : value;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
}

function str(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() ? value : undefined;
}

export function normalizeGrowthRoi(raw: unknown): GrowthRoi {
  const root = asRecord(raw);
  const inputsRaw = { ...root, ...asRecord(root.inputs) };
  const outputsRaw = { ...root, ...asRecord(root.outputs) };
  // Country: prefer the backend's, else infer India from a legacy
  // INR-only reply, else the foreign-first US default.
  const rawCountry = str(root.country) ?? str(inputsRaw.country);
  const hasLegacyInr =
    inputsRaw.average_value_inr !== undefined ||
    outputsRaw.recovered_revenue_inr !== undefined;
  const country: CountryCode = isCountryCode(rawCountry)
    ? rawCountry
    : hasLegacyInr
      ? "IN"
      : "US";
  const preset = getCountryPreset(country);
  const currency = str(root.currency) ?? preset.currency;
  const currency_symbol = str(root.currency_symbol) ?? preset.currencySymbol;

  const average_value = num(
    inputsRaw.average_value ?? inputsRaw.average_value_inr,
  );
  const monthly_fee = num(inputsRaw.monthly_fee ?? inputsRaw.monthly_fee_inr);
  const setup_fee = num(inputsRaw.setup_fee ?? inputsRaw.setup_fee_inr);
  const inputs: GrowthRoiInputs = {
    country,
    currency,
    currency_symbol,
    missed_calls_per_day: num(inputsRaw.missed_calls_per_day),
    booking_conversion_rate: num(inputsRaw.booking_conversion_rate),
    average_value,
    working_days_per_month: num(inputsRaw.working_days_per_month),
    monthly_fee,
    setup_fee,
    average_value_inr: numOrNull(inputsRaw.average_value_inr) ?? undefined,
    monthly_fee_inr: numOrNull(inputsRaw.monthly_fee_inr) ?? undefined,
    setup_fee_inr: numOrNull(inputsRaw.setup_fee_inr) ?? undefined,
  };

  const recovered_revenue = num(
    outputsRaw.recovered_revenue ?? outputsRaw.recovered_revenue_inr,
  );
  const net_gain = num(outputsRaw.net_gain ?? outputsRaw.net_gain_inr);
  const outputs: GrowthRoiOutputs = {
    recovered_bookings_per_month: num(
      outputsRaw.recovered_bookings_per_month,
    ),
    recovered_revenue,
    net_gain,
    // Legacy mirrors so older components/tests keep reading numbers.
    recovered_revenue_inr: num(
      outputsRaw.recovered_revenue_inr ?? recovered_revenue,
    ),
    net_gain_inr: num(outputsRaw.net_gain_inr ?? net_gain),
    payback_days: numOrNull(outputsRaw.payback_days),
    break_even_bookings_per_month: num(
      outputsRaw.break_even_bookings_per_month,
    ),
  };
  const missedPerMonth = numOrNull(outputsRaw.missed_calls_per_month);
  if (missedPerMonth !== null) outputs.missed_calls_per_month = missedPerMonth;
  const firstMonth = numOrNull(outputsRaw.total_first_month_cost_inr);
  if (firstMonth !== null) outputs.total_first_month_cost_inr = firstMonth;
  const roiMultiple = numOrNull(outputsRaw.roi_multiple);
  if (roiMultiple !== null) outputs.roi_multiple = roiMultiple;
  const firstMonthNet = numOrNull(
    outputsRaw.first_month_net_gain ?? outputsRaw.first_month_net_gain_inr,
  );
  if (firstMonthNet !== null) {
    outputs.first_month_net_gain = firstMonthNet;
    outputs.first_month_net_gain_inr = firstMonthNet;
  }
  outputs.explanation = str(outputsRaw.explanation);

  const pricingRaw = asRecord(root.proposed_pricing);
  const proposed_pricing: ProposedPricing | undefined =
    Object.keys(pricingRaw).length > 0
      ? {
          setup_fee: num(pricingRaw.setup_fee),
          first_month_fee: num(pricingRaw.first_month_fee),
          currency: str(pricingRaw.currency) ?? currency,
          status: str(pricingRaw.status) ?? preset.pricingStatus,
        }
      : undefined;
  // Honest default: foreign pricing is proposed until the backend
  // (and Ashish) say otherwise; India is the approved offer.
  const pricing_status =
    str(root.pricing_status) ??
    proposed_pricing?.status ??
    preset.pricingStatus;

  return {
    country,
    currency,
    currency_symbol,
    pricing_status,
    proposed_pricing,
    inputs,
    outputs,
  };
}

export function normalizeOwnerDigest(raw: unknown): OwnerDigest {
  const root = asRecord(raw);
  const counts: Record<string, number> = {};
  for (const [key, value] of Object.entries(asRecord(root.counts))) {
    if (typeof value === "number" && Number.isFinite(value)) {
      counts[key] = value;
    }
  }
  // The backend sends today's counts flat (bookings_today, …).
  if (Object.keys(counts).length === 0) {
    for (const key of [
      "bookings_today",
      "cancellations_today",
      "calls_today",
      "after_hours_saves",
    ]) {
      if (typeof root[key] === "number") counts[key] = root[key] as number;
    }
  }
  const top_actions = (Array.isArray(root.top_actions)
    ? root.top_actions
    : []
  ).map((item) => {
    if (typeof item === "string") return { title: item };
    const r = asRecord(item);
    return {
      title: str(r.title) ?? str(r.label) ?? str(r.action) ?? "Action",
      detail: str(r.detail) ?? str(r.description),
      priority: str(r.priority),
    };
  });
  let recall_segments: RecallSegment[] = [];
  if (Array.isArray(root.recall_segments)) {
    recall_segments = root.recall_segments.map((item) => {
      if (typeof item === "string") return { name: item, count: 0 };
      const r = asRecord(item);
      return {
        name: str(r.name) ?? str(r.label) ?? str(r.segment) ?? "Segment",
        count: num(r.count ?? r.patients ?? r.size),
        detail: str(r.detail) ?? str(r.description),
      };
    });
  } else {
    // Backend shape: { due_checkup: [patient, …], lapsed_patient: […] }.
    recall_segments = Object.entries(asRecord(root.recall_segments)).map(
      ([name, value]) => {
        const rows = Array.isArray(value) ? value : [];
        const first = asRecord(rows[0]);
        return {
          name: name.replace(/[_-]+/g, " ").replace(/^./, (c) => c.toUpperCase()),
          count:
            typeof value === "number"
              ? value
              : Array.isArray(value)
                ? rows.length
                : num(asRecord(value).count),
          detail: str(first.reason) ?? str(asRecord(value).detail),
        };
      },
    );
  }
  const reasonsOf = (r: Raw): string[] =>
    Array.isArray(r.reasons)
      ? r.reasons.filter((x): x is string => typeof x === "string")
      : [];
  const priority_callbacks: PriorityCallback[] = (
    Array.isArray(root.priority_callbacks) ? root.priority_callbacks : []
  ).map((item) => {
    if (typeof item === "string") return { reason: item };
    const r = asRecord(item);
    const reasons = reasonsOf(r);
    return {
      ...r,
      patient_name: str(r.patient_name) ?? str(r.name),
      phone: str(r.caller_phone_masked) ?? str(r.phone_masked) ?? str(r.phone),
      priority: str(r.level) ?? str(r.priority),
      level: str(r.level),
      score: numOrNull(r.score) ?? undefined,
      reasons,
      reason: str(r.reason) ?? (reasons.join(" ") || str(r.summary)),
      outcome: str(r.outcome),
      summary: str(r.summary),
      created_at: str(r.created_at),
    };
  });
  const no_show_risks: NoShowRisk[] = (
    Array.isArray(root.no_show_risks) ? root.no_show_risks : []
  ).map((item) => {
    if (typeof item === "string") return { reason: item };
    const r = asRecord(item);
    const reasons = reasonsOf(r);
    return {
      ...r,
      patient_name: str(r.patient_name) ?? str(r.name),
      risk: str(r.level) ?? str(r.risk),
      level: str(r.level),
      score: numOrNull(r.score) ?? undefined,
      reasons,
      reason:
        str(r.reason) ??
        ([...reasons, str(r.recommended_action)].filter(Boolean).join(" ") ||
          undefined),
      recommended_action: str(r.recommended_action),
      phone_masked: str(r.phone_masked),
      start: str(r.start),
      doctor: str(r.doctor),
    };
  });
  return {
    counts,
    estimated_revenue_protected_inr: num(
      root.estimated_revenue_protected_inr,
    ),
    top_actions,
    recall_segments,
    priority_callbacks,
    no_show_risks,
    demo_mode:
      typeof root.demo_mode === "boolean" ? root.demo_mode : undefined,
    generated_at: str(root.generated_at),
    summary: str(root.summary),
    date: str(root.date),
    clinic_name: str(root.clinic_name),
    average_value_inr: numOrNull(root.average_value_inr) ?? undefined,
    call_outcomes: Object.fromEntries(
      Object.entries(asRecord(root.call_outcomes)).filter(
        (entry): entry is [string, number] => typeof entry[1] === "number",
      ),
    ),
  };
}

export function normalizeReadiness(raw: unknown): Readiness {
  const root = asRecord(raw);
  const checks = (Array.isArray(root.checks) ? root.checks : []).map(
    (item) => {
      const r = asRecord(item);
      return {
        key: str(r.key) ?? str(r.label) ?? "check",
        label: str(r.label) ?? str(r.key) ?? "Check",
        status: str(r.status) ?? "pending",
        detail: str(r.detail) ?? str(r.description) ?? "",
      };
    },
  );
  let summary = str(root.summary);
  if (!summary && root.summary && typeof root.summary === "object") {
    const s = asRecord(root.summary);
    summary =
      str(s.message) ??
      str(s.detail) ??
      (typeof s.passed === "number" && typeof s.total === "number"
        ? `${s.passed} of ${s.total} checks passing`
        : undefined);
  }
  if (!summary && checks.length > 0) {
    const ready = checks.filter((c) =>
      ["ready", "pass", "passed", "ok"].includes(c.status.toLowerCase()),
    ).length;
    summary = `${ready} of ${checks.length} checks ready`;
  }
  const live_ready = root.live_ready === true;
  // Backend: demo_ready (can show a demo) vs live_ready (can go
  // live). Demo mode = demo-ready but not live-ready.
  const demo_mode =
    root.demo_mode === true ||
    (root.demo_ready === true && !live_ready);
  const stringList = (value: unknown): string[] | undefined =>
    Array.isArray(value)
      ? value.filter((x): x is string => typeof x === "string")
      : undefined;
  return {
    checks,
    summary,
    demo_mode,
    demo_ready:
      typeof root.demo_ready === "boolean" ? root.demo_ready : undefined,
    // Never claim live-ready while in demo mode, whatever else arrives.
    live_ready: live_ready && root.demo_mode !== true,
    next_live_gates: stringList(root.next_live_gates),
    database_backend: str(root.database_backend),
    // Compliance route (/api/compliance/readiness?country=…).
    country: isCountryCode(root.country) ? root.country : undefined,
    regime: str(root.regime),
    blockers: stringList(root.blockers),
    next_actions: stringList(root.next_actions),
    disclaimer: str(root.disclaimer),
  };
}

export function normalizeDemoScenarios(raw: unknown): DemoScenarios {
  const root = asRecord(raw);
  const list = Array.isArray(raw)
    ? raw
    : Array.isArray(root.scenarios)
      ? root.scenarios
      : [];
  const scenarios: DemoScenario[] = list.map((item) => {
    if (typeof item === "string") return { title: item };
    const r = asRecord(item);
    return {
      ...r,
      id: str(r.id) ?? str(r.key),
      key: str(r.key) ?? str(r.id),
      title: str(r.title) ?? str(r.name) ?? str(r.label) ?? "Demo scenario",
      description: str(r.description) ?? str(r.detail),
      language: str(r.language),
      expected_outcome: str(r.expected_outcome),
      proof_points: Array.isArray(r.proof_points)
        ? r.proof_points.filter((x): x is string => typeof x === "string")
        : undefined,
      // patient_lines are deliberately not surfaced: demo scripts
      // contain example phone numbers that look like real PII.
      patient_lines: undefined,
    };
  });
  return {
    scenarios,
    demo_mode:
      typeof root.demo_mode === "boolean" ? root.demo_mode : undefined,
    country: isCountryCode(root.country) ? root.country : undefined,
    locale:
      root.locale && typeof root.locale === "object"
        ? asRecord(root.locale)
        : undefined,
  };
}

export const api = {
  me: () => apiJson<Me>("/auth/me"),
  listAppointments: (params?: { status?: string; doctor?: string }) => {
    const q = new URLSearchParams();
    if (params?.status) q.set("status", params.status);
    if (params?.doctor) q.set("doctor", params.doctor);
    const suffix = q.toString() ? `?${q}` : "";
    return apiJson<Appointment[]>(`/api/appointments${suffix}`);
  },
  bookAppointment: (body: {
    patient_name: string;
    phone: string;
    doctor: string;
    reason: string;
    start: string;
  }) =>
    apiJson<Appointment>("/api/appointments", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  rescheduleAppointment: (id: number, start: string) =>
    apiJson<Appointment>(`/api/appointments/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ start }),
    }),
  cancelAppointment: (id: number) =>
    apiJson<Appointment>(`/api/appointments/${id}`, { method: "DELETE" }),
  listCalls: () => apiJson<CallLog[]>("/api/calls"),
  listAudit: () => apiJson<AuditEntry[]>("/api/audit"),
  listUsers: () => apiJson<ClinicUser[]>("/api/users"),
  getSettings: () => apiJson<ClinicSettings>("/api/clinic/settings"),
  updateSettings: (patch: Partial<ClinicSettings>) =>
    apiJson<ClinicSettings>("/api/clinic/settings", {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  getBilling: () => apiJson<BillingInfo>("/api/billing"),
  subscribe: () =>
    apiJson<{
      subscription_id: string;
      short_url: string | null;
      plan_id: string;
      status: string;
    }>("/api/billing/subscribe", { method: "POST" }),
  getGrowthRoi: async (params?: GrowthRoiParams): Promise<GrowthRoi> => {
    // Send the new country-aware contract in a stable order;
    // legacy *_inr inputs are translated to the new names.
    const p = params ?? {};
    const ordered: [string, string | number | undefined][] = [
      ["country", p.country],
      ["missed_calls_per_day", p.missed_calls_per_day],
      ["booking_conversion_rate", p.booking_conversion_rate],
      ["average_value", p.average_value ?? p.average_value_inr],
      ["working_days_per_month", p.working_days_per_month],
      ["monthly_fee", p.monthly_fee ?? p.monthly_fee_inr],
      ["setup_fee", p.setup_fee ?? p.setup_fee_inr],
    ];
    const q = new URLSearchParams();
    for (const [key, value] of ordered) {
      if (value === undefined || value === null) continue;
      if (typeof value === "number" && !Number.isFinite(value)) continue;
      q.set(key, String(value));
    }
    const suffix = q.toString() ? `?${q}` : "";
    return normalizeGrowthRoi(
      await apiJson<unknown>(`/api/growth/roi${suffix}`),
    );
  },
  getOwnerDigest: async (): Promise<OwnerDigest> =>
    normalizeOwnerDigest(await apiJson<unknown>("/api/growth/owner-digest")),
  getReadiness: async (): Promise<Readiness> =>
    normalizeReadiness(await apiJson<unknown>("/api/readiness")),
  /** Foreign-first compliance view: regime, blockers and the
   * demo-vs-live disclaimer for one country. */
  getComplianceReadiness: async (
    country: CountryCode,
  ): Promise<Readiness> =>
    normalizeReadiness(
      await apiJson<unknown>(
        `/api/compliance/readiness?country=${country}`,
      ),
    ),
  getDemoScenarios: async (country?: CountryCode): Promise<DemoScenarios> =>
    normalizeDemoScenarios(
      await apiJson<unknown>(
        country
          ? `/api/demo/scenarios?country=${country}`
          : "/api/demo/scenarios",
      ),
    ),
};

/** Format an ISO datetime for display in the clinic timezone. */
export function formatWhen(iso: string, timeZone?: string): string {
  const date = new Date(iso);
  return new Intl.DateTimeFormat("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
    ...(timeZone ? { timeZone } : {}),
  }).format(date);
}

/** Mask a phone number for display in lists (staff can still see
 * the full number on the appointment itself via the API). */
export function maskPhone(phone: string): string {
  const digits = phone.replace(/\D/g, "");
  if (digits.length <= 4) return phone;
  return `******${digits.slice(-4)}`;
}
