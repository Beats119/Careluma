import { describe, expect, it } from "vitest";
import {
  COUNTRY_PRESETS,
  DEFAULT_COUNTRY,
  formatMoney,
  getCountryPreset,
  pricingStatusLabel,
} from "./country-presets";

describe("country presets (foreign-first)", () => {
  it("lists US, UK, CA, AU, AE before India and defaults to US", () => {
    expect(COUNTRY_PRESETS.map((p) => p.code)).toEqual([
      "US",
      "UK",
      "CA",
      "AU",
      "AE",
      "IN",
    ]);
    expect(DEFAULT_COUNTRY).toBe("US");
  });

  it("carries the proposed foreign pricing, labelled pending approval", () => {
    const byCode = Object.fromEntries(COUNTRY_PRESETS.map((p) => [p.code, p]));
    expect(byCode.US).toMatchObject({
      currency: "USD",
      currencySymbol: "$",
      setupFee: 1500,
      firstMonthFee: 497,
      pricingStatus: "proposed_pending_approval",
    });
    expect(byCode.UK).toMatchObject({
      currency: "GBP",
      currencySymbol: "£",
      setupFee: 1200,
      firstMonthFee: 397,
      pricingStatus: "proposed_pending_approval",
    });
    expect(byCode.CA).toMatchObject({
      currency: "CAD",
      setupFee: 2000,
      firstMonthFee: 697,
      pricingStatus: "proposed_pending_approval",
    });
    expect(byCode.AU).toMatchObject({
      currency: "AUD",
      setupFee: 2300,
      firstMonthFee: 797,
      pricingStatus: "proposed_pending_approval",
    });
    expect(byCode.AE).toMatchObject({
      currency: "AED",
      setupFee: 5500,
      firstMonthFee: 1797,
      pricingStatus: "proposed_pending_approval",
    });
  });

  it("keeps India as the approved-pricing backup market", () => {
    expect(getCountryPreset("IN")).toMatchObject({
      currency: "INR",
      currencySymbol: "₹",
      setupFee: 15000,
      firstMonthFee: 5000,
      pricingStatus: "approved",
    });
  });

  it("mirrors the backend locale average-case-value defaults", () => {
    const byCode = Object.fromEntries(COUNTRY_PRESETS.map((p) => [p.code, p]));
    expect(byCode.US.averageValue).toBe(350);
    expect(byCode.UK.averageValue).toBe(250);
    expect(byCode.CA.averageValue).toBe(450);
    expect(byCode.AU.averageValue).toBe(500);
    expect(byCode.AE.averageValue).toBe(1200);
    expect(byCode.IN.averageValue).toBe(1200);
  });

  it("gives every preset an editable average case value and working days", () => {
    for (const preset of COUNTRY_PRESETS) {
      expect(preset.averageValue).toBeGreaterThan(0);
      expect(preset.workingDaysPerMonth).toBeGreaterThanOrEqual(20);
      expect(preset.workingDaysPerMonth).toBeLessThanOrEqual(31);
    }
  });

  it("falls back safely for unknown codes and formats money per currency", () => {
    expect(getCountryPreset("XX").code).toBe("US");
    expect(getCountryPreset(undefined).code).toBe("US");
    expect(formatMoney(11550, getCountryPreset("US"))).toBe("$11,550");
    expect(formatMoney(6203, getCountryPreset("UK"))).toBe("£6,203");
    expect(formatMoney(-5000, getCountryPreset("IN"))).toBe("-₹5,000");
    expect(formatMoney(null, getCountryPreset("US"))).toBe("—");
  });

  it("labels proposed vs approved pricing honestly", () => {
    expect(pricingStatusLabel("proposed_pending_approval")).toMatch(
      /proposed.*pending approval/i,
    );
    expect(pricingStatusLabel("approved")).toMatch(/approved/i);
    expect(pricingStatusLabel(undefined)).toMatch(/proposed.*pending approval/i);
  });
});
