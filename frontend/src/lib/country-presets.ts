/**
 * Country/currency presets for the foreign-first growth dashboard
 * and landing page — the single frontend source of truth for the
 * per-country ROI defaults and pricing labels.
 *
 * Honesty rule: the foreign prices below are PROPOSED and pending
 * Ashish's approval. They must always be labelled
 * "proposed — pending approval" and never presented as a confirmed
 * offer. Only the India price (₹15,000 setup + ₹5,000/month) is
 * approved. If the backend returns its own `proposed_pricing` /
 * `pricing_status`, the UI prefers those values but keeps the same
 * labelling.
 */

export type CountryCode = "US" | "UK" | "CA" | "AU" | "AE" | "IN";

export type PricingStatus = "proposed_pending_approval" | "approved";

export interface CountryPreset {
  code: CountryCode;
  /** Display name, e.g. "United States". */
  label: string;
  /** ISO currency code the backend echoes back, e.g. "USD". */
  currency: string;
  currencySymbol: string;
  /** BCP-47 locale for number grouping. */
  locale: string;
  /** Editable default average case/appointment value, local currency. */
  averageValue: number;
  workingDaysPerMonth: number;
  /** One-time setup fee from the (proposed or approved) pricing. */
  setupFee: number;
  /** First-month fee; also the ROI calculator's monthly-fee default. */
  firstMonthFee: number;
  pricingStatus: PricingStatus;
}

/** Foreign-first order: US/UK lead, India is the backup market. */
export const COUNTRY_PRESETS: CountryPreset[] = [
  {
    code: "US",
    label: "United States",
    currency: "USD",
    currencySymbol: "$",
    locale: "en-US",
    averageValue: 350,
    workingDaysPerMonth: 22,
    setupFee: 1500,
    firstMonthFee: 497,
    pricingStatus: "proposed_pending_approval",
  },
  {
    code: "UK",
    label: "United Kingdom",
    currency: "GBP",
    currencySymbol: "£",
    locale: "en-GB",
    averageValue: 250,
    workingDaysPerMonth: 22,
    setupFee: 1200,
    firstMonthFee: 397,
    pricingStatus: "proposed_pending_approval",
  },
  {
    code: "CA",
    label: "Canada",
    currency: "CAD",
    currencySymbol: "CA$",
    locale: "en-CA",
    averageValue: 450,
    workingDaysPerMonth: 22,
    setupFee: 2000,
    firstMonthFee: 697,
    pricingStatus: "proposed_pending_approval",
  },
  {
    code: "AU",
    label: "Australia",
    currency: "AUD",
    currencySymbol: "A$",
    locale: "en-AU",
    averageValue: 500,
    workingDaysPerMonth: 22,
    setupFee: 2300,
    firstMonthFee: 797,
    pricingStatus: "proposed_pending_approval",
  },
  {
    code: "AE",
    label: "UAE",
    currency: "AED",
    currencySymbol: "AED ",
    locale: "en-AE",
    averageValue: 1200,
    workingDaysPerMonth: 22,
    setupFee: 5500,
    firstMonthFee: 1797,
    pricingStatus: "proposed_pending_approval",
  },
  {
    code: "IN",
    label: "India",
    currency: "INR",
    currencySymbol: "₹",
    locale: "en-IN",
    averageValue: 1200,
    workingDaysPerMonth: 26,
    setupFee: 15000,
    firstMonthFee: 5000,
    pricingStatus: "approved",
  },
];

export const DEFAULT_COUNTRY: CountryCode = "US";

export function isCountryCode(value: unknown): value is CountryCode {
  return (
    typeof value === "string" &&
    COUNTRY_PRESETS.some((preset) => preset.code === value)
  );
}

/** Preset for a code, falling back to the US default for anything
 * unknown so the UI never renders a currency it cannot label. */
export function getCountryPreset(
  code: string | null | undefined,
): CountryPreset {
  return (
    COUNTRY_PRESETS.find((preset) => preset.code === code) ??
    COUNTRY_PRESETS[0]
  );
}

/** Human label for a pricing status. Anything that is not
 * explicitly "approved" is treated as proposed — the safe,
 * honest default for foreign pricing. */
export function pricingStatusLabel(
  status: string | null | undefined,
): string {
  return status === "approved"
    ? "Approved pricing"
    : "Proposed pricing — pending approval";
}

/** Format an amount with the preset's symbol and grouping, e.g.
 * "$11,550", "£6,203", "-₹5,000". A backend-supplied symbol can
 * override the preset's (pass it as `symbolOverride`). */
export function formatMoney(
  value: number | null | undefined,
  preset: CountryPreset,
  symbolOverride?: string,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  const rounded = Math.round(value);
  const sign = rounded < 0 ? "-" : "";
  const symbol = symbolOverride?.trim() ? symbolOverride : preset.currencySymbol;
  return `${sign}${symbol}${Math.abs(rounded).toLocaleString(preset.locale)}`;
}
