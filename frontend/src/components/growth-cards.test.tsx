import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  DEFAULT_ROI_INPUTS,
  OwnerDigestCard,
  ReadinessCard,
  RoiCard,
  formatInr,
  roiInputsForCountry,
} from "./growth-cards";
import type { GrowthRoi, OwnerDigest, Readiness } from "@/lib/types";

const roi: GrowthRoi = {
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
  inputs: { ...DEFAULT_ROI_INPUTS },
  outputs: {
    recovered_bookings_per_month: 33,
    recovered_revenue: 11550,
    recovered_revenue_inr: 11550,
    net_gain: 11053,
    net_gain_inr: 11053,
    payback_days: 4,
    break_even_bookings_per_month: 1.42,
  },
};

describe("formatInr", () => {
  it("formats rupees in Indian grouping and handles missing values", () => {
    expect(formatInr(31200)).toBe("₹31,200");
    expect(formatInr(-5000)).toBe("-₹5,000");
    expect(formatInr(null)).toBe("—");
    expect(formatInr(undefined)).toBe("—");
  });
});

describe("RoiCard", () => {
  it("defaults to the US preset with $ outputs and proposed-pricing labelling", async () => {
    const user = userEvent.setup();
    const onRecalculate = vi.fn();
    render(
      <RoiCard roi={roi} loading={false} error="" onRecalculate={onRecalculate} />,
    );
    expect(screen.getByText(/estimate, not a promise/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/country/i)).toHaveValue("US");
    expect(screen.getByLabelText(/missed calls per day/i)).toHaveValue(5);
    expect(screen.getByLabelText(/booking conversion/i)).toHaveValue(30);
    expect(screen.getByLabelText(/average (appointment|case) value/i)).toHaveValue(350);
    expect(screen.getByLabelText(/monthly fee/i)).toHaveValue(497);
    expect(screen.getByLabelText(/setup fee/i)).toHaveValue(1500);
    expect(screen.getByText("$11,550")).toBeInTheDocument();
    expect(screen.getByText("$11,053")).toBeInTheDocument();
    expect(screen.getByText(/33/)).toBeInTheDocument();
    expect(screen.getByText(/4 days/)).toBeInTheDocument();
    expect(
      screen.getAllByText(/proposed pricing.*pending approval/i).length,
    ).toBeGreaterThan(0);
    expect(screen.getByText(/proposed — pending approval/i)).toBeInTheDocument();

    const missed = screen.getByLabelText(/missed calls per day/i);
    await user.clear(missed);
    await user.type(missed, "8");
    await user.click(screen.getByRole("button", { name: /recalculate/i }));
    expect(onRecalculate).toHaveBeenCalledWith(
      expect.objectContaining({
        country: "US",
        missed_calls_per_day: 8,
        // UI collects a percent; the API receives a 0–1 rate.
        booking_conversion_rate: 0.3,
        average_value: 350,
        working_days_per_month: 22,
        monthly_fee: 497,
        setup_fee: 1500,
      }),
    );
  });

  it("switching country applies that preset and recalculates in its currency", async () => {
    const user = userEvent.setup();
    const onRecalculate = vi.fn();
    const onCountryChange = vi.fn();
    render(
      <RoiCard
        roi={roi}
        loading={false}
        error=""
        onRecalculate={onRecalculate}
        onCountryChange={onCountryChange}
      />,
    );
    const selector = screen.getByLabelText(/country/i);
    // Foreign-first order, India last as backup.
    expect(
      Array.from(selector.querySelectorAll("option")).map((o) => o.value),
    ).toEqual(["US", "UK", "CA", "AU", "AE", "IN"]);

    await user.selectOptions(selector, "UK");
    expect(onCountryChange).toHaveBeenCalledWith("UK");
    expect(onRecalculate).toHaveBeenCalledWith(
      expect.objectContaining({
        country: "UK",
        average_value: 250,
        monthly_fee: 397,
        setup_fee: 1200,
      }),
    );
    expect(screen.getByLabelText(/average (appointment|case) value/i)).toHaveValue(250);
    expect(screen.getByLabelText(/monthly fee/i)).toHaveValue(397);
    expect(screen.getAllByText(/£/).length).toBeGreaterThan(0);
  });

  it("labels India as approved pricing with ₹ outputs", () => {
    const inputs = roiInputsForCountry("IN");
    render(
      <RoiCard
        roi={{
          country: "IN",
          currency: "INR",
          currency_symbol: "₹",
          pricing_status: "approved",
          inputs,
          outputs: {
            recovered_bookings_per_month: 39,
            recovered_revenue: 31200,
            recovered_revenue_inr: 31200,
            net_gain: 26200,
            net_gain_inr: 26200,
            payback_days: 15,
            break_even_bookings_per_month: 6.25,
          },
        }}
        loading={false}
        error=""
        onRecalculate={vi.fn()}
      />,
    );
    expect(screen.getByLabelText(/country/i)).toHaveValue("IN");
    expect(screen.getByText("₹31,200")).toBeInTheDocument();
    expect(screen.getAllByText(/approved pricing/i).length).toBeGreaterThan(0);
expect(screen.queryByText(/not yet a confirmed offer/i)).not.toBeInTheDocument();
  });

  it("rejects an out-of-range conversion rate without calling the API", async () => {
    const user = userEvent.setup();
    const onRecalculate = vi.fn();
    render(
      <RoiCard roi={null} loading={false} error="" onRecalculate={onRecalculate} />,
    );
    const conversion = screen.getByLabelText(/booking conversion/i);
    await user.clear(conversion);
    await user.type(conversion, "140");
    await user.click(screen.getByRole("button", { name: /recalculate/i }));
    expect(onRecalculate).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(/between 0 and 100/i);
  });

  it("shows errors and a no-payback state honestly", () => {
    render(
      <RoiCard
        roi={{
          inputs: { ...DEFAULT_ROI_INPUTS },
          outputs: {
            ...roi.outputs,
            net_gain: -1000,
            net_gain_inr: -1000,
            payback_days: null,
          },
        }}
        loading={false}
        error="ROI service unavailable"
        onRecalculate={vi.fn()}
      />,
    );
    expect(screen.getByText(/ROI service unavailable/)).toBeInTheDocument();
    expect(screen.getByText(/no payback/i)).toBeInTheDocument();
  });
});

describe("OwnerDigestCard", () => {
  it("renders counts, protected revenue, actions, recalls, callbacks and risks", () => {
    const digest: OwnerDigest = {
      counts: { appointments_today: 12, calls_today: 20, missed_calls: 3 },
      estimated_revenue_protected_inr: 9600,
      top_actions: [{ title: "Call back 3 missed callers", detail: "Oldest first" }],
      recall_segments: [{ name: "Cleaning due", count: 14, detail: "6+ months" }],
      priority_callbacks: [
        {
          patient_name: "Asha",
          phone: "+919876543210",
          reason: "Asked for evening slot",
          priority: "high",
        },
      ],
      no_show_risks: [
        { patient_name: "Ravi", doctor: "Dr. Mehta", risk: "high", reason: "No confirmation" },
      ],
    };
    render(<OwnerDigestCard digest={digest} loading={false} error="" />);
    expect(screen.getByText(/owner digest/i)).toBeInTheDocument();
    expect(screen.getByText("Appointments today")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("₹9,600")).toBeInTheDocument();
    expect(screen.getByText(/estimated/i)).toBeInTheDocument();
    expect(screen.getByText(/Call back 3 missed callers/)).toBeInTheDocument();
    expect(screen.getByText(/Cleaning due/)).toBeInTheDocument();
    expect(screen.getByText(/Asha/)).toBeInTheDocument();
    // Phone numbers are masked in lists.
    expect(screen.queryByText(/9876543210/)).not.toBeInTheDocument();
    expect(screen.getByText(/\*\*\*\*\*\*3210/)).toBeInTheDocument();
    expect(screen.getByText(/Ravi/)).toBeInTheDocument();
  });

  it("shows honest empty and error states", () => {
    const { rerender } = render(
      <OwnerDigestCard
        digest={{
          counts: {},
          estimated_revenue_protected_inr: 0,
          top_actions: [],
          recall_segments: [],
          priority_callbacks: [],
          no_show_risks: [],
        }}
        loading={false}
        error=""
      />,
    );
    expect(screen.getByText(/no priority callbacks/i)).toBeInTheDocument();
    expect(screen.getByText(/no no-show risks/i)).toBeInTheDocument();
    rerender(<OwnerDigestCard digest={null} loading={false} error="Digest unavailable" />);
    expect(screen.getByText(/Digest unavailable/)).toBeInTheDocument();
  });
});

describe("ReadinessCard", () => {
  it("labels demo mode honestly and never claims live", () => {
    const readiness: Readiness = {
      checks: [
        { key: "plivo", label: "Plivo number", status: "blocked", detail: "Awaiting clinic approval" },
        { key: "booking", label: "Booking engine", status: "pass", detail: "No double-booking checks pass" },
      ],
      summary: "1 of 2 checks passing",
      demo_mode: true,
      live_ready: false,
    };
    render(<ReadinessCard readiness={readiness} loading={false} error="" />);
    expect(screen.getByText(/demo mode/i)).toBeInTheDocument();
    expect(screen.getByText(/not live-ready/i)).toBeInTheDocument();
    expect(screen.getByText(/Awaiting clinic approval/)).toBeInTheDocument();
    expect(screen.queryByText(/^live$/i)).not.toBeInTheDocument();
  });

  it("shows compliance regime, blockers, next actions and disclaimer when present", () => {
    render(
      <ReadinessCard
        readiness={{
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
          next_actions: ["Sign the BAA before any live patient data"],
          disclaimer: "Demo only — no PHI in demo scenarios.",
        }}
        loading={false}
        error=""
      />,
    );
    expect(screen.getAllByText(/HIPAA \/ BAA/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/BAA not signed/).length).toBeGreaterThan(0);
    expect(
      screen.getByText(/Sign the BAA before any live patient data/),
    ).toBeInTheDocument();
    expect(screen.getByText(/no PHI in demo/i)).toBeInTheDocument();
    expect(screen.getByText(/not live-ready/i)).toBeInTheDocument();
  });

  it("only claims live-ready when the API says so and demo is off", () => {
    render(
      <ReadinessCard
        readiness={{
          checks: [{ key: "plivo", label: "Plivo number", status: "pass", detail: "Approved" }],
          summary: "All checks passing",
          demo_mode: false,
          live_ready: true,
        }}
        loading={false}
        error=""
      />,
    );
    expect(screen.getByText(/live-ready/i)).toBeInTheDocument();
    expect(screen.queryByText(/demo mode/i)).not.toBeInTheDocument();
  });
});
