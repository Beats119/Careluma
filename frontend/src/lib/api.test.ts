import { afterEach, describe, expect, it, vi } from "vitest";
import { api, apiFetch } from "./api";

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("apiFetch — 401 → refresh → retry", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("retries once after a successful refresh", async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        calls.push(url);
        if (url === "/api/backend/api/appointments") {
          // First call: expired access token. Second: after refresh.
          return calls.filter((u) => u === url).length === 1
            ? jsonResponse(401, { detail: "expired" })
            : jsonResponse(200, []);
        }
        if (url === "/api/auth/refresh") return jsonResponse(200, { ok: true });
        throw new Error(`unexpected fetch ${url}`);
      }),
    );
    const res = await apiFetch("/api/appointments");
    expect(res.status).toBe(200);
    expect(calls).toEqual([
      "/api/backend/api/appointments",
      "/api/auth/refresh",
      "/api/backend/api/appointments",
    ]);
  });

  it("does not retry when the refresh fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url === "/api/auth/refresh") {
          return jsonResponse(401, { detail: "expired" });
        }
        return jsonResponse(401, { detail: "expired" });
      }),
    );
    const res = await apiFetch("/api/appointments");
    expect(res.status).toBe(401);
  });

  it("does not refresh on a non-401 error", async () => {
    const fetchMock = vi.fn(async () => jsonResponse(422, { detail: "bad" }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(api.listAppointments()).rejects.toThrow("bad");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("surfaces the backend's detail message on errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(422, { detail: "unknown doctor 'Dr. Nobody'." }),
      ),
    );
    await expect(api.listAppointments()).rejects.toThrow("unknown doctor");
  });
});

describe("growth / readiness / demo API", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("getGrowthRoi sends country + new params and normalises the reply", async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse(200, {
        country: "US",
        currency: "USD",
        currency_symbol: "$",
        pricing_status: "proposed_pending_approval",
        proposed_pricing: {
          setup_fee: 1500,
          first_month_fee: 497,
          currency: "USD",
          status: "proposed_pending_approval",
        },
        inputs: {
          missed_calls_per_day: 5,
          booking_conversion_rate: 0.3,
          average_value: 350,
          working_days_per_month: 22,
          monthly_fee: 497,
          setup_fee: 1500,
        },
        recovered_bookings_per_month: 33,
        recovered_revenue: 11550,
        net_gain: 11053,
        first_month_net_gain: 9553,
        payback_days: 6,
        break_even_bookings_per_month: 1.42,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const roi = await api.getGrowthRoi({
      country: "US",
      missed_calls_per_day: 5,
      booking_conversion_rate: 0.3,
      average_value: 350,
      working_days_per_month: 22,
      monthly_fee: 497,
      setup_fee: 1500,
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/backend/api/growth/roi?country=US&missed_calls_per_day=5&booking_conversion_rate=0.3&average_value=350&working_days_per_month=22&monthly_fee=497&setup_fee=1500",
      expect.anything(),
    );
    expect(roi.country).toBe("US");
    expect(roi.currency).toBe("USD");
    expect(roi.currency_symbol).toBe("$");
    expect(roi.pricing_status).toBe("proposed_pending_approval");
    expect(roi.proposed_pricing).toMatchObject({
      setup_fee: 1500,
      first_month_fee: 497,
      status: "proposed_pending_approval",
    });
    expect(roi.inputs.average_value).toBe(350);
    expect(roi.inputs.monthly_fee).toBe(497);
    expect(roi.outputs.recovered_revenue).toBe(11550);
    expect(roi.outputs.net_gain).toBe(11053);
    expect(roi.outputs.first_month_net_gain).toBe(9553);
  });

  it("getGrowthRoi translates legacy INR params and falls back to old INR fields", async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse(200, {
        inputs: {
          missed_calls_per_day: 5,
          booking_conversion_rate: 0.3,
          average_value_inr: 800,
          working_days_per_month: 26,
          monthly_fee_inr: 5000,
          setup_fee_inr: 15000,
        },
        outputs: {
          recovered_bookings_per_month: 39,
          recovered_revenue_inr: 31200,
          net_gain_inr: 26200,
          first_month_net_gain_inr: 11200,
          payback_days: 15,
          break_even_bookings_per_month: 6.25,
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const roi = await api.getGrowthRoi({
      country: "IN",
      missed_calls_per_day: 5,
      booking_conversion_rate: 0.3,
      average_value_inr: 800,
      monthly_fee_inr: 5000,
      setup_fee_inr: 15000,
    });
    const url = fetchMock.mock.calls[0][0] as string;
    expect(url).toContain("country=IN");
    expect(url).toContain("average_value=800");
    expect(url).toContain("monthly_fee=5000");
    expect(url).toContain("setup_fee=15000");
    expect(url).not.toContain("_inr=");
    // Old-shape reply: new fields mirror the INR ones, India is approved.
    expect(roi.country).toBe("IN");
    expect(roi.currency_symbol).toBe("₹");
    expect(roi.pricing_status).toBe("approved");
    expect(roi.inputs.average_value).toBe(800);
    expect(roi.outputs.recovered_revenue).toBe(31200);
    expect(roi.outputs.net_gain).toBe(26200);
    expect(roi.outputs.first_month_net_gain).toBe(11200);
  });

  it("getComplianceReadiness and country demo scenarios hit the new routes", async () => {
    const urls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        urls.push(url);
        if (url.includes("/api/compliance/readiness")) {
          return jsonResponse(200, {
            country: "UK",
            regime: "UK GDPR / DPA",
            demo_ready: true,
            live_ready: false,
            checks: [
              {
                key: "dpa",
                label: "Data processing agreement",
                status: "pending",
                detail: "DPA not signed yet.",
              },
            ],
            blockers: ["DPA not signed"],
            next_actions: ["Sign the DPA"],
            disclaimer: "Demo only; no real patient data.",
          });
        }
        if (url.includes("/api/demo/scenarios")) {
          return jsonResponse(200, {
            country: "UK",
            locale: { language: "en-GB", currency: "GBP" },
            scenarios: [{ id: "book", title: "Book a check-up" }],
          });
        }
        throw new Error(`unexpected fetch ${url}`);
      }),
    );
    const readiness = await api.getComplianceReadiness("UK");
    expect(readiness.country).toBe("UK");
    expect(readiness.regime).toMatch(/DPA/);
    expect(readiness.demo_mode).toBe(true);
    expect(readiness.live_ready).toBe(false);
    expect(readiness.blockers).toEqual(["DPA not signed"]);
    expect(readiness.next_actions).toEqual(["Sign the DPA"]);
    expect(readiness.disclaimer).toMatch(/no real patient data/i);

    const demo = await api.getDemoScenarios("UK");
    expect(demo.country).toBe("UK");
    expect(demo.locale).toMatchObject({ language: "en-GB" });
    expect(demo.scenarios[0].title).toBe("Book a check-up");
    expect(urls).toEqual([
      "/api/backend/api/compliance/readiness?country=UK",
      "/api/backend/api/demo/scenarios?country=UK",
    ]);
  });

  it("getGrowthRoi tolerates a flat reply shape", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(200, {
          missed_calls_per_day: 5,
          booking_conversion_rate: 0.3,
          average_value_inr: 800,
          working_days_per_month: 26,
          monthly_fee_inr: 5000,
          setup_fee_inr: 15000,
          recovered_bookings_per_month: 39,
          recovered_revenue_inr: 31200,
          net_gain_inr: 26200,
          payback_days: null,
          break_even_bookings_per_month: 6.25,
        }),
      ),
    );
    const roi = await api.getGrowthRoi();
    expect(roi.outputs.payback_days).toBeNull();
    expect(roi.outputs.net_gain_inr).toBe(26200);
  });

  it("getOwnerDigest, getReadiness and getDemoScenarios hit their routes", async () => {
    const urls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        urls.push(url);
        if (url.endsWith("/api/growth/owner-digest")) {
          return jsonResponse(200, {
            counts: { appointments_today: 12 },
            estimated_revenue_protected_inr: 9600,
            top_actions: ["Call back missed callers"],
            recall_segments: { "Cleaning due": 14 },
            priority_callbacks: [],
            no_show_risks: [],
          });
        }
        if (url.endsWith("/api/readiness")) {
          return jsonResponse(200, {
            checks: [
              { key: "plivo", label: "Plivo", status: "blocked", detail: "Pending" },
            ],
            summary: { passed: 0, total: 1 },
            demo_mode: true,
            live_ready: false,
          });
        }
        if (url.endsWith("/api/demo/scenarios")) {
          return jsonResponse(200, {
            scenarios: [{ id: "book", title: "Book a cleaning", description: "Hindi booking" }],
          });
        }
        throw new Error(`unexpected fetch ${url}`);
      }),
    );
    const digest = await api.getOwnerDigest();
    expect(digest.counts.appointments_today).toBe(12);
    expect(digest.top_actions[0]).toEqual(
      expect.objectContaining({ title: "Call back missed callers" }),
    );
    expect(digest.recall_segments[0]).toEqual(
      expect.objectContaining({ name: "Cleaning due", count: 14 }),
    );
    const readiness = await api.getReadiness();
    expect(readiness.demo_mode).toBe(true);
    expect(readiness.live_ready).toBe(false);
    expect(readiness.summary).toMatch(/0 of 1/);
    const demo = await api.getDemoScenarios();
    expect(demo.scenarios[0].title).toBe("Book a cleaning");
    expect(urls).toEqual([
      "/api/backend/api/growth/owner-digest",
      "/api/backend/api/readiness",
      "/api/backend/api/demo/scenarios",
    ]);
  });

  it("normalises the backend's actual v2 payload shapes", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.includes("/api/growth/roi")) {
          // Inputs nested, outputs flat, plus explanation.
          return jsonResponse(200, {
            inputs: {
              missed_calls_per_day: 6,
              booking_conversion_rate: 0.35,
              average_value_inr: 1200,
              working_days_per_month: 26,
              monthly_fee_inr: 5000,
              setup_fee_inr: 15000,
            },
            recovered_bookings_per_month: 54.6,
            recovered_revenue_inr: 65520,
            net_gain_inr: 60520,
            first_month_net_gain_inr: 45520,
            break_even_bookings_per_month: 5,
            payback_days: 8,
            roi_multiple: 13.1,
            explanation: "6 missed calls/day x 35% booking conversion x 26 days = 54.6 recovered bookings/month.",
          });
        }
        if (url.endsWith("/api/growth/owner-digest")) {
          return jsonResponse(200, {
            date: "2026-12-16",
            clinic_name: "Demo Clinic",
            bookings_today: 8,
            cancellations_today: 1,
            calls_today: 11,
            call_outcomes: { booked: 8, human_handoff: 1 },
            after_hours_saves: 2,
            estimated_revenue_protected_inr: 9600,
            average_value_inr: 1200,
            priority_callbacks: [
              {
                score: 90,
                level: "urgent",
                reasons: ["Emergency language detected; human follow-up first."],
                caller_phone_masked: "******3210",
                outcome: "emergency_escalated",
                created_at: "2026-12-16T10:00:00+05:30",
                summary: "chest pain",
              },
            ],
            no_show_risks: [
              {
                score: 65,
                level: "high",
                reasons: ["Reminder not sent yet."],
                patient_name: "Ravi",
                phone_masked: "******1234",
                start: "2026-12-20T10:00:00+05:30",
                recommended_action: "Send reminder and ask for confirmation today.",
              },
            ],
            recall_segments: {
              due_checkup: [{ patient_name: "Asha", reason: "Around six months since the last visit." }],
              lapsed_patient: [],
              post_treatment_follow_up: [{}, {}],
            },
            top_actions: ["Call back 1 high-priority patient(s) first."],
          });
        }
        if (url.endsWith("/api/readiness")) {
          return jsonResponse(200, {
            demo_ready: true,
            live_ready: false,
            database_backend: "sqlite",
            checks: [
              { key: "safety_guardrails", label: "Safety guardrails", status: "ready", detail: "Enabled." },
              { key: "telephony", label: "Telephony (Plivo)", status: "demo", detail: "Plivo is not configured. Demo only." },
            ],
            next_live_gates: ["Telephony (Plivo)"],
          });
        }
        if (url.endsWith("/api/demo/scenarios")) {
          return jsonResponse(200, {
            scenarios: [
              {
                id: "emergency_escalation",
                title: "Emergency symptoms are escalated",
                patient_lines: ["My father has chest pain."],
                expected_outcome: "emergency_escalated",
                proof_points: ["Normal booking stops immediately."],
              },
            ],
          });
        }
        throw new Error(`unexpected fetch ${url}`);
      }),
    );

    const roi = await api.getGrowthRoi();
    expect(roi.outputs.recovered_bookings_per_month).toBe(54.6);
    expect(roi.outputs.first_month_net_gain_inr).toBe(45520);
    expect(roi.outputs.explanation).toMatch(/54\.6 recovered/);

    const digest = await api.getOwnerDigest();
    expect(digest.counts).toEqual({
      bookings_today: 8,
      cancellations_today: 1,
      calls_today: 11,
      after_hours_saves: 2,
    });
    expect(digest.recall_segments).toEqual([
      expect.objectContaining({ name: "Due checkup", count: 1 }),
      expect.objectContaining({ name: "Lapsed patient", count: 0 }),
      expect.objectContaining({ name: "Post treatment follow up", count: 2 }),
    ]);
    expect(digest.priority_callbacks[0]).toEqual(
      expect.objectContaining({
        priority: "urgent",
        phone: "******3210",
        score: 90,
      }),
    );
    expect(digest.priority_callbacks[0].reason).toMatch(/Emergency language/);
    expect(digest.no_show_risks[0]).toEqual(
      expect.objectContaining({ risk: "high", patient_name: "Ravi" }),
    );
    expect(digest.no_show_risks[0].reason).toMatch(/Send reminder/);

    const readiness = await api.getReadiness();
    expect(readiness.demo_mode).toBe(true);
    expect(readiness.live_ready).toBe(false);
    expect(readiness.summary).toBe("1 of 2 checks ready");
    expect(readiness.next_live_gates).toEqual(["Telephony (Plivo)"]);

    const demo = await api.getDemoScenarios();
    expect(demo.scenarios[0].expected_outcome).toBe("emergency_escalated");
    expect(demo.scenarios[0].proof_points).toEqual([
      "Normal booking stops immediately.",
    ]);
    expect(demo.scenarios[0].patient_lines).toBeUndefined();
  });
});
