import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import GrowthPage from "@/app/dashboard/growth/page";

const mocks = vi.hoisted(() => ({
  getGrowthRoi: vi.fn(),
  getOwnerDigest: vi.fn(),
  getReadiness: vi.fn(),
  getComplianceReadiness: vi.fn(),
  getDemoScenarios: vi.fn(),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const orig = await importOriginal<typeof import("@/lib/api")>();
  return { ...orig, api: { ...orig.api, ...mocks } };
});

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getGrowthRoi.mockResolvedValue({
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
      country: "US",
      currency: "USD",
      currency_symbol: "$",
      missed_calls_per_day: 5,
      booking_conversion_rate: 0.3,
      average_value: 350,
      working_days_per_month: 22,
      monthly_fee: 497,
      setup_fee: 1500,
    },
    outputs: {
      recovered_bookings_per_month: 33,
      recovered_revenue: 11550,
      recovered_revenue_inr: 11550,
      net_gain: 11053,
      net_gain_inr: 11053,
      payback_days: 4,
      break_even_bookings_per_month: 1.42,
    },
  });
  mocks.getOwnerDigest.mockResolvedValue({
    counts: { appointments_today: 12 },
    estimated_revenue_protected_inr: 9600,
    top_actions: [{ title: "Call back missed callers" }],
    recall_segments: [],
    priority_callbacks: [],
    no_show_risks: [],
  });
  mocks.getComplianceReadiness.mockResolvedValue({
    country: "US",
    regime: "HIPAA / BAA",
    checks: [
      {
        key: "baa",
        label: "Business associate agreement",
        status: "pending",
        detail: "BAA not signed yet.",
      },
    ],
    summary: "0 of 1 checks ready",
    demo_mode: true,
    demo_ready: true,
    live_ready: false,
    blockers: ["BAA not signed"],
    next_actions: ["Sign the BAA"],
    disclaimer: "Demo only — no PHI.",
  });
  mocks.getReadiness.mockResolvedValue({
    checks: [
      {
        key: "plivo",
        label: "Plivo number",
        status: "blocked",
        detail: "Awaiting clinic approval",
      },
    ],
    summary: "0 of 1 checks passing",
    demo_mode: true,
    live_ready: false,
  });
  mocks.getDemoScenarios.mockResolvedValue({
    country: "US",
    locale: { language: "en-US", currency: "USD" },
    scenarios: [{ id: "book", title: "Book a cleaning", description: "Hindi booking" }],
  });
});

describe("GrowthPage", () => {
  it("loads ROI, digest, readiness and demo scenarios with demo labelling", async () => {
    render(<GrowthPage />);
    expect(await screen.findByText("$11,550")).toBeInTheDocument();
    expect(screen.getByText("₹9,600")).toBeInTheDocument();
    expect(screen.getByText(/Book a cleaning/)).toBeInTheDocument();
    expect(screen.getAllByText(/demo mode/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/not live-ready/i)).toBeInTheDocument();
    expect(mocks.getGrowthRoi).toHaveBeenCalledWith(
      expect.objectContaining({
        country: "US",
        missed_calls_per_day: 5,
        monthly_fee: 497,
        setup_fee: 1500,
      }),
    );
    expect(mocks.getComplianceReadiness).toHaveBeenCalledWith("US");
    expect(mocks.getDemoScenarios).toHaveBeenCalledWith("US");
    expect(
      screen.getAllByText(/proposed pricing.*pending approval/i).length,
    ).toBeGreaterThan(0);
  });

  it("keeps other sections when one route is unavailable", async () => {
    mocks.getComplianceReadiness.mockRejectedValue(new Error("404 not found"));
    mocks.getReadiness.mockRejectedValue(new Error("404 not found"));
    render(<GrowthPage />);
    expect(await screen.findByText("$11,550")).toBeInTheDocument();
    expect(screen.getByText(/Readiness checks unavailable/)).toBeInTheDocument();
    expect(screen.getByText(/not live-ready/i)).toBeInTheDocument();
    expect(screen.getByText(/Call back missed callers/)).toBeInTheDocument();
  });
});
