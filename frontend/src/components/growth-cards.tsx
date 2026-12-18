/**
 * Growth dashboard cards (v2 + foreign-first): missed-call ROI
 * estimate with a country/currency preset selector, the owner
 * digest, launch/compliance readiness and demo scenarios.
 *
 * Honesty rules baked into the copy: ROI numbers are an estimate
 * from the practice's own inputs, never a promise; foreign pricing
 * is labelled "proposed — pending approval" (only India pricing is
 * approved); revenue protected is labelled estimated; readiness
 * only says "live-ready" when the API says so and demo mode is
 * off; patient phone numbers are masked in lists.
 */
"use client";

import * as React from "react";
import {
  AlertTriangle,
  Calculator,
  CheckCircle2,
  ClipboardList,
  Clock3,
  Globe2,
  PhoneCall,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  Users,
  XCircle,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { FormError, Input, Label, Select } from "@/components/ui/form";
import { EmptyState, Spinner } from "@/components/ui/states";
import { formatWhen, maskPhone } from "@/lib/api";
import {
  COUNTRY_PRESETS,
  DEFAULT_COUNTRY,
  formatMoney,
  getCountryPreset,
  isCountryCode,
  pricingStatusLabel,
  type CountryCode,
  type CountryPreset,
} from "@/lib/country-presets";
import type {
  DemoScenarios,
  GrowthRoi,
  GrowthRoiInputs,
  OwnerDigest,
  Readiness,
} from "@/lib/types";

export { formatMoney };

/** ROI inputs for a country preset: the practice edits missed
 * calls / conversion to its own numbers; average case value and
 * fees start from the preset (proposed foreign pricing, approved
 * India pricing). */
export function roiInputsForCountry(
  country: CountryCode,
  base?: Partial<GrowthRoiInputs>,
): GrowthRoiInputs {
  const preset = getCountryPreset(country);
  return {
    country: preset.code,
    currency: preset.currency,
    currency_symbol: preset.currencySymbol,
    missed_calls_per_day: base?.missed_calls_per_day ?? (preset.code === "IN" ? 6 : 5),
    booking_conversion_rate: base?.booking_conversion_rate ?? (preset.code === "IN" ? 0.35 : 0.3),
    average_value: preset.averageValue,
    working_days_per_month: preset.workingDaysPerMonth,
    monthly_fee: preset.firstMonthFee,
    setup_fee: preset.setupFee,
  };
}

/** Foreign-first default: a US practice. India remains selectable
 * as the backup market with its approved ₹ pricing. */
export const DEFAULT_ROI_INPUTS: GrowthRoiInputs =
  roiInputsForCountry(DEFAULT_COUNTRY);

export function formatInr(value: number | null | undefined): string {
  return formatMoney(value, getCountryPreset("IN"));
}

function formatNumber(value: number, locale = "en-US"): string {
  return Number.isInteger(value)
    ? value.toLocaleString(locale)
    : value.toLocaleString(locale, { maximumFractionDigits: 1 });
}

function humaniseKey(key: string): string {
  const words = key.replace(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function LoadingLine({ label }: { label: string }) {
  return (
    <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status" aria-live="polite">
      <Spinner className="size-4" /> {label}
    </p>
  );
}

/* ------------------------------------------------------------------ */
/* ROI                                                                 */
/* ------------------------------------------------------------------ */

type RoiFieldKey =
  | "missed_calls_per_day"
  | "conversion_percent"
  | "average_value"
  | "working_days_per_month"
  | "monthly_fee"
  | "setup_fee";

function roiFields(preset: CountryPreset): {
  key: RoiFieldKey;
  label: string;
  hint: string;
  step: string;
  min: string;
  max?: string;
}[] {
  const symbol = preset.currencySymbol.trim();
  const money = (value: number) => formatMoney(value, preset);
  const pricingNote =
    preset.pricingStatus === "approved"
      ? "Approved pricing"
      : "Proposed pricing — pending approval";
  return [
    {
      key: "missed_calls_per_day",
      label: "Missed calls per day",
      hint: "Calls that ring out, hit voicemail or a busy desk today.",
      step: "1",
      min: "0",
    },
    {
      key: "conversion_percent",
      label: "Booking conversion (%)",
      hint: "Share of recovered calls that become appointments.",
      step: "1",
      min: "0",
      max: "100",
    },
    {
      key: "average_value",
      label: `Average case value (${symbol})`,
      hint: `Appointment plus typical follow-on revenue. ${preset.label} default: ${money(preset.averageValue)} — edit to yours.`,
      step: "10",
      min: "0",
    },
    {
      key: "working_days_per_month",
      label: "Working days per month",
      hint: "Days the practice takes appointments.",
      step: "1",
      min: "1",
      max: "31",
    },
    {
      key: "monthly_fee",
      label: `Monthly fee (${symbol})`,
      hint: `${pricingNote}: ${money(preset.firstMonthFee)} first month.`,
      step: "10",
      min: "0",
    },
    {
      key: "setup_fee",
      label: `One-time setup fee (${symbol})`,
      hint: `${pricingNote}: ${money(preset.setupFee)}, used for payback.`,
      step: "50",
      min: "0",
    },
  ];
}

function inputsToFields(inputs: GrowthRoiInputs): Record<RoiFieldKey, string> {
  // Tolerate a backend that echoes the rate as a percent (30 not 0.3).
  const rate = inputs.booking_conversion_rate;
  const percent = rate > 1 ? rate : rate * 100;
  return {
    missed_calls_per_day: String(inputs.missed_calls_per_day),
    conversion_percent: String(Math.round(percent * 10) / 10),
    average_value: String(inputs.average_value),
    working_days_per_month: String(inputs.working_days_per_month),
    monthly_fee: String(inputs.monthly_fee),
    setup_fee: String(inputs.setup_fee),
  };
}

export function RoiCard({
  roi,
  loading,
  error,
  onRecalculate,
  country,
  onCountryChange,
}: {
  roi: GrowthRoi | null;
  loading: boolean;
  error: string;
  onRecalculate: (inputs: GrowthRoiInputs) => void;
  /** Controlled country (growth page also reloads compliance/demo). */
  country?: CountryCode;
  onCountryChange?: (country: CountryCode) => void;
}) {
  const uid = React.useId();
  const [internalCountry, setInternalCountry] = React.useState<CountryCode>(
    roi?.country ?? DEFAULT_COUNTRY,
  );
  const selectedCountry = country ?? internalCountry;
  const preset = getCountryPreset(selectedCountry);
  const [fields, setFields] = React.useState<Record<RoiFieldKey, string>>(() =>
    inputsToFields(roi?.inputs ?? DEFAULT_ROI_INPUTS),
  );
  const [validation, setValidation] = React.useState("");
  const syncedRef = React.useRef<string>("");

  // Sync the form when fresh ROI data arrives (initial load or a
  // recalculation), without clobbering in-progress typing otherwise.
  React.useEffect(() => {
    if (!roi) return;
    const key = JSON.stringify(roi.inputs);
    if (key !== syncedRef.current) {
      syncedRef.current = key;
      setFields(inputsToFields(roi.inputs));
      if (!country) setInternalCountry(roi.country);
    }
  }, [roi, country]);

  function parsedFields(): Record<RoiFieldKey, number> | null {
    const parsed = Object.fromEntries(
      Object.entries(fields).map(([k, v]) => [k, Number(v)]),
    ) as Record<RoiFieldKey, number>;
    if (Object.values(parsed).some((v) => !Number.isFinite(v) || v < 0)) {
      setValidation("Enter numbers of 0 or more in every field.");
      return null;
    }
    if (parsed.average_value <= 0) {
      setValidation(
        `Average case value must be more than ${formatMoney(0, preset)}.`,
      );
      return null;
    }
    if (parsed.conversion_percent > 100) {
      setValidation("Booking conversion must be between 0 and 100%.");
      return null;
    }
    if (
      parsed.working_days_per_month < 1 ||
      parsed.working_days_per_month > 31
    ) {
      setValidation("Working days per month must be between 1 and 31.");
      return null;
    }
    setValidation("");
    return parsed;
  }

  function toInputs(
    forCountry: CountryCode,
    parsed: Record<RoiFieldKey, number>,
  ): GrowthRoiInputs {
    const p = getCountryPreset(forCountry);
    return {
      country: p.code,
      currency: p.currency,
      currency_symbol: p.currencySymbol,
      missed_calls_per_day: parsed.missed_calls_per_day,
      booking_conversion_rate: parsed.conversion_percent / 100,
      average_value: parsed.average_value,
      working_days_per_month: parsed.working_days_per_month,
      monthly_fee: parsed.monthly_fee,
      setup_fee: parsed.setup_fee,
    };
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const parsed = parsedFields();
    if (parsed) onRecalculate(toInputs(selectedCountry, parsed));
  }

  /** Switching country applies that preset's case value, fees and
   * working days (keeping missed calls / conversion) and
   * recalculates immediately in the new currency. */
  function changeCountry(next: string) {
    if (!isCountryCode(next)) return;
    const nextPreset = getCountryPreset(next);
    const current = Object.fromEntries(
      Object.entries(fields).map(([k, v]) => [k, Number(v)]),
    ) as Record<RoiFieldKey, number>;
    const inputs = roiInputsForCountry(next, {
      missed_calls_per_day: Number.isFinite(current.missed_calls_per_day)
        ? current.missed_calls_per_day
        : undefined,
      booking_conversion_rate:
        Number.isFinite(current.conversion_percent) &&
        current.conversion_percent >= 0 &&
        current.conversion_percent <= 100
          ? current.conversion_percent / 100
          : undefined,
    });
    setInternalCountry(nextPreset.code);
    setFields(inputsToFields(inputs));
    setValidation("");
    // Let the next ROI reply re-sync the form even if inputs match.
    syncedRef.current = "";
    onCountryChange?.(nextPreset.code);
    onRecalculate(inputs);
  }

  const outputs = roi?.outputs;
  // Prefer the backend's pricing status/symbol for the country it
  // actually calculated; fall back to the selected preset.
  const pricingStatus =
    roi && roi.country === selectedCountry
      ? roi.pricing_status
      : preset.pricingStatus;
  const proposed = pricingStatus !== "approved";
  const symbolOverride =
    roi && roi.country === selectedCountry ? roi.currency_symbol : undefined;
  const money = (value: number | null | undefined) =>
    formatMoney(value, preset, symbolOverride);
  const proposedPricing =
    roi && roi.country === selectedCountry ? roi.proposed_pricing : undefined;
  const setupFeeShown = proposedPricing?.setup_fee ?? preset.setupFee;
  const firstMonthShown =
    proposedPricing?.first_month_fee ?? preset.firstMonthFee;

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2">
            <Calculator className="size-5 text-primary" />
            Missed-call ROI
          </CardTitle>
          <span className="flex flex-wrap gap-2">
            <Badge variant={proposed ? "warning" : "success"}>
              {pricingStatusLabel(pricingStatus)}
            </Badge>
            <Badge variant="secondary">Estimate</Badge>
          </span>
        </div>
        <CardDescription>
          What recovering missed calls could be worth at your numbers.
          This is an estimate, not a promise — pick your country, change
          the inputs to match your practice and recalculate.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <div className="flex flex-col gap-1.5 sm:max-w-sm">
          <Label htmlFor={`${uid}-country`}>
            <Globe2 className="mr-1 inline size-4" />
            Country / currency
          </Label>
          <Select
            id={`${uid}-country`}
            value={selectedCountry}
            onChange={(e) => changeCountry(e.target.value)}
          >
            {COUNTRY_PRESETS.map((p) => (
              <option key={p.code} value={p.code}>
                {p.label} ({p.currency} {p.currencySymbol.trim()})
                {p.pricingStatus === "approved"
                  ? " — approved pricing"
                  : " — proposed pricing"}
              </option>
            ))}
          </Select>
          <p className="text-xs leading-relaxed text-muted-foreground">
            {proposed ? (
              <>
                {preset.label} pricing is{" "}
                <strong>proposed — pending approval</strong>:{" "}
                {money(setupFeeShown)} setup + {money(firstMonthShown)}{" "}
                first month. It is not yet a confirmed offer; the
                estimate below uses it only as an editable input.
              </>
            ) : (
              <>
                India pricing is <strong>approved</strong>:{" "}
                {money(setupFeeShown)} setup + {money(firstMonthShown)}{" "}
                per month.
              </>
            )}
          </p>
        </div>

        <form
          noValidate
          onSubmit={submit}
          className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3"
        >
          {roiFields(preset).map((field) => (
            <div key={field.key} className="flex flex-col gap-1.5">
              <Label htmlFor={`${uid}-${field.key}`}>{field.label}</Label>
              <Input
                id={`${uid}-${field.key}`}
                type="number"
                inputMode="decimal"
                step={field.step}
                min={field.min}
                max={field.max}
                value={fields[field.key]}
                onChange={(e) =>
                  setFields((prev) => ({ ...prev, [field.key]: e.target.value }))
                }
              />
              <p className="text-xs text-muted-foreground">{field.hint}</p>
            </div>
          ))}
          <div className="flex items-end">
            <Button type="submit" disabled={loading} className="w-full sm:w-auto">
              <TrendingUp />
              {loading ? "Calculating…" : "Recalculate"}
            </Button>
          </div>
        </form>
        <FormError>{validation || error}</FormError>

        {loading && !outputs ? (
          <LoadingLine label="Calculating your estimate…" />
        ) : outputs ? (
          <>
            <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <div className="rounded-lg bg-muted/60 p-3">
                <dt className="text-xs font-medium text-muted-foreground">
                  Recovered bookings / month
                </dt>
                <dd className="mt-1 text-2xl font-bold">
                  {formatNumber(
                    outputs.recovered_bookings_per_month,
                    preset.locale,
                  )}
                </dd>
              </div>
              <div className="rounded-lg bg-muted/60 p-3">
                <dt className="text-xs font-medium text-muted-foreground">
                  Recovered revenue / month
                </dt>
                <dd className="mt-1 text-2xl font-bold">
                  {money(outputs.recovered_revenue)}
                </dd>
              </div>
              <div className="rounded-lg bg-muted/60 p-3">
                <dt className="text-xs font-medium text-muted-foreground">
                  Net gain / month
                </dt>
                <dd
                  className={`mt-1 text-2xl font-bold ${
                    outputs.net_gain >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
                  }`}
                >
                  {money(outputs.net_gain)}
                </dd>
              </div>
              <div className="rounded-lg bg-muted/60 p-3">
                <dt className="text-xs font-medium text-muted-foreground">
                  Payback (setup + first fee)
                </dt>
                <dd className="mt-1 text-2xl font-bold">
                  {outputs.payback_days === null
                    ? "No payback"
                    : `${formatNumber(outputs.payback_days, preset.locale)} days`}
                </dd>
                {outputs.payback_days === null ? (
                  <p className="text-xs text-muted-foreground">
                    At these inputs, recovered revenue does not cover
                    the fee.
                  </p>
                ) : null}
              </div>
              <div className="rounded-lg bg-muted/60 p-3">
                <dt className="text-xs font-medium text-muted-foreground">
                  Break-even
                </dt>
                <dd className="mt-1 text-2xl font-bold">
                  {outputs.break_even_bookings_per_month.toLocaleString(preset.locale, {
                    maximumFractionDigits: 2,
                  })}
                </dd>
                <p className="text-xs text-muted-foreground">
                  bookings/month to cover the monthly fee
                  {outputs.break_even_bookings_per_month > 0 &&
                  !Number.isInteger(outputs.break_even_bookings_per_month)
                    ? ` (round up to ${Math.ceil(outputs.break_even_bookings_per_month)})`
                    : ""}
                  .
                </p>
              </div>
            </dl>
            {outputs.explanation ? (
              <p className="text-sm text-muted-foreground">
                {outputs.explanation}
              </p>
            ) : null}
            <p className="text-xs leading-relaxed text-muted-foreground">
              Estimate only, from the inputs above, in {preset.currency}.
              It excludes phone-call charges, taxes and any revenue
              beyond the average case value you entered.
              {outputs.first_month_net_gain !== undefined
                ? ` First month, after setup and the first fee: ${money(outputs.first_month_net_gain)}.`
                : ""}{" "}
              Your real result depends on how many calls you actually
              miss today — a demo and pilot measure that instead of
              guessing.
            </p>
          </>
        ) : (
          <EmptyState
            title="No estimate yet"
            description="Enter your practice's numbers and recalculate to see the missed-call math."
          />
        )}
      </CardContent>
    </Card>
  );
}

/* ------------------------------------------------------------------ */
/* Owner digest                                                        */
/* ------------------------------------------------------------------ */

function priorityVariant(priority?: string): "destructive" | "warning" | "secondary" {
  const p = (priority ?? "").toLowerCase();
  if (p === "high" || p === "urgent" || p === "critical") return "destructive";
  if (p === "medium" || p === "normal") return "warning";
  return "secondary";
}

export function OwnerDigestCard({
  digest,
  loading,
  error,
}: {
  digest: OwnerDigest | null;
  loading: boolean;
  error: string;
}) {
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2">
            <ClipboardList className="size-5 text-primary" />
            Owner digest
          </CardTitle>
          {digest?.demo_mode ? <Badge variant="warning">Demo data</Badge> : null}
        </div>
        <CardDescription>
          Today&apos;s counts, the revenue the receptionist protected,
          and what needs your attention first.
          {digest?.clinic_name || digest?.date
            ? ` ${[digest.clinic_name, digest.date].filter(Boolean).join(" · ")}`
            : ""}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <FormError>{error}</FormError>
        {loading && !digest ? (
          <LoadingLine label="Loading today's digest…" />
        ) : !digest ? (
          error ? null : (
            <EmptyState
              title="No digest yet"
              description="Once calls and bookings come in, the daily digest shows up here."
            />
          )
        ) : (
          <>
            <div className="flex flex-wrap items-end justify-between gap-3 rounded-lg bg-muted/60 p-4">
              <div>
                <p className="text-xs font-medium text-muted-foreground">
                  Estimated revenue protected
                </p>
                <p className="mt-1 text-3xl font-bold">
                  {formatInr(digest.estimated_revenue_protected_inr)}
                </p>
              </div>
              <p className="max-w-xs text-xs leading-relaxed text-muted-foreground">
                Bookings today valued at{" "}
                {digest.average_value_inr
                  ? `${formatInr(digest.average_value_inr)} average appointment value`
                  : "your average appointment value"}{" "}
                — an indicator, not audited revenue.
              </p>
            </div>

            {Object.keys(digest.counts).length > 0 ? (
              <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
                {Object.entries(digest.counts).map(([key, value]) => (
                  <div key={key} className="rounded-lg border border-border p-3">
                    <dt className="text-xs font-medium text-muted-foreground">
                      {humaniseKey(key)}
                    </dt>
                    <dd className="mt-1 text-xl font-bold">
                      {value.toLocaleString("en-IN")}
                    </dd>
                  </div>
                ))}
              </dl>
            ) : null}

            {digest.summary ? (
              <p className="text-sm text-muted-foreground">{digest.summary}</p>
            ) : null}

            <div className="grid gap-5 lg:grid-cols-2">
              <section aria-label="Top actions">
                <h3 className="flex items-center gap-2 text-sm font-semibold">
                  <TrendingUp className="size-4 text-primary" /> Top actions
                </h3>
                {digest.top_actions.length === 0 ? (
                  <p className="mt-2 text-sm text-muted-foreground">
                    Nothing needs action right now.
                  </p>
                ) : (
                  <ol className="mt-2 space-y-2">
                    {digest.top_actions.map((action, i) => (
                      <li key={i} className="flex items-start gap-2 text-sm">
                        <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-secondary text-xs font-bold text-secondary-foreground">
                          {i + 1}
                        </span>
                        <span>
                          <span className="font-medium">{action.title}</span>
                          {action.priority ? (
                            <Badge
                              variant={priorityVariant(action.priority)}
                              className="ml-2 capitalize"
                            >
                              {action.priority}
                            </Badge>
                          ) : null}
                          {action.detail ? (
                            <span className="block text-muted-foreground">
                              {action.detail}
                            </span>
                          ) : null}
                        </span>
                      </li>
                    ))}
                  </ol>
                )}
              </section>

              <section aria-label="Recall segments">
                <h3 className="flex items-center gap-2 text-sm font-semibold">
                  <Users className="size-4 text-primary" /> Recall segments
                </h3>
                {digest.recall_segments.length === 0 ? (
                  <p className="mt-2 text-sm text-muted-foreground">
                    No recall segments yet — patients due a follow-up
                    will be grouped here.
                  </p>
                ) : (
                  <ul className="mt-2 space-y-2">
                    {digest.recall_segments.map((segment, i) => (
                      <li
                        key={i}
                        className="flex items-center justify-between gap-2 text-sm"
                      >
                        <span>
                          <span className="font-medium">{segment.name}</span>
                          {segment.detail ? (
                            <span className="block text-muted-foreground">
                              {segment.detail}
                            </span>
                          ) : null}
                        </span>
                        <Badge variant="secondary">
                          {segment.count.toLocaleString("en-IN")} patients
                        </Badge>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section aria-label="Priority callbacks">
                <h3 className="flex items-center gap-2 text-sm font-semibold">
                  <PhoneCall className="size-4 text-primary" /> Priority
                  callbacks
                </h3>
                {digest.priority_callbacks.length === 0 ? (
                  <p className="mt-2 text-sm text-muted-foreground">
                    No priority callbacks waiting.
                  </p>
                ) : (
                  <ul className="mt-2 space-y-2">
                    {digest.priority_callbacks.map((callback, i) => (
                      <li key={i} className="text-sm">
                        <span className="font-medium">
                          {callback.patient_name ?? callback.name ?? "Caller"}
                        </span>
                        {callback.priority ? (
                          <Badge
                            variant={priorityVariant(callback.priority)}
                            className="ml-2 capitalize"
                          >
                            {callback.priority}
                          </Badge>
                        ) : null}
                        <span className="block text-muted-foreground">
                          {[
                            callback.phone ? maskPhone(callback.phone) : null,
                            callback.score !== undefined
                              ? `score ${callback.score}/100`
                              : null,
                            callback.outcome
                              ? humaniseKey(callback.outcome)
                              : null,
                            callback.reason,
                            callback.due_at
                              ? `due ${formatWhen(callback.due_at)}`
                              : callback.created_at
                                ? formatWhen(callback.created_at)
                                : null,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section aria-label="No-show risks">
                <h3 className="flex items-center gap-2 text-sm font-semibold">
                  <AlertTriangle className="size-4 text-primary" /> No-show
                  risks
                </h3>
                {digest.no_show_risks.length === 0 ? (
                  <p className="mt-2 text-sm text-muted-foreground">
                    No no-show risks flagged.
                  </p>
                ) : (
                  <ul className="mt-2 space-y-2">
                    {digest.no_show_risks.map((risk, i) => (
                      <li key={i} className="text-sm">
                        <span className="font-medium">
                          {risk.patient_name ?? risk.name ?? "Patient"}
                        </span>
                        {risk.risk ? (
                          <Badge
                            variant={priorityVariant(risk.risk)}
                            className="ml-2 capitalize"
                          >
                            {risk.risk} risk
                          </Badge>
                        ) : null}
                        <span className="block text-muted-foreground">
                          {[
                            risk.doctor,
                            risk.start ? formatWhen(risk.start) : null,
                            risk.score !== undefined
                              ? `score ${risk.score}/100`
                              : null,
                            risk.reason,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}

/* ------------------------------------------------------------------ */
/* Readiness                                                           */
/* ------------------------------------------------------------------ */

function readinessMeta(status: string): {
  label: string;
  variant: "success" | "warning" | "destructive" | "secondary";
  Icon: typeof CheckCircle2;
} {
  const s = status.toLowerCase();
  if (["pass", "passed", "ok", "ready", "live"].includes(s)) {
    return { label: "Ready", variant: "success", Icon: CheckCircle2 };
  }
  if (s === "demo") {
    return { label: "Demo only", variant: "warning", Icon: Clock3 };
  }
  if (["warn", "warning", "pending", "not_configured"].includes(s)) {
    return {
      label: humaniseKey(s),
      variant: "warning",
      Icon: Clock3,
    };
  }
  if (["fail", "failed", "blocked", "error"].includes(s)) {
    return { label: humaniseKey(s), variant: "destructive", Icon: XCircle };
  }
  return { label: humaniseKey(s || "unknown"), variant: "secondary", Icon: Clock3 };
}

export function ReadinessCard({
  readiness,
  loading,
  error,
}: {
  readiness: Readiness | null;
  loading: boolean;
  error: string;
}) {
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="size-5 text-primary" />
            Launch readiness
          </CardTitle>
          {readiness ? (
            readiness.live_ready && !readiness.demo_mode ? (
              <Badge variant="success">Live-ready</Badge>
            ) : (
              <span className="flex gap-2">
                {readiness.demo_mode ? (
                  <Badge variant="warning">Demo mode</Badge>
                ) : null}
                <Badge variant="secondary">Not live-ready</Badge>
              </span>
            )
          ) : null}
        </div>
        <CardDescription>
          {readiness?.live_ready && !readiness.demo_mode
            ? "Every launch check passes, including the practice's approved phone number."
            : readiness?.regime
              ? `Demo-first for ${readiness.country ?? "this country"} (${readiness.regime}): no live patient data and no live number until the agreement, telecom checks and the checks below pass.`
              : "Demo-first: no live number is promised until the clinic's Plivo approval and the checks below pass."}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <FormError>{error}</FormError>
        {loading && !readiness ? (
          <LoadingLine label="Checking launch readiness…" />
        ) : !readiness ? (
          error ? null : (
            <EmptyState
              title="Readiness unknown"
              description="Launch checks have not reported yet — treat this clinic as not live-ready until they do."
            />
          )
        ) : (
          <>
            {readiness.summary ? (
              <p className="text-sm font-medium">{readiness.summary}</p>
            ) : null}
            {readiness.regime ? (
              <p className="text-sm text-muted-foreground">
                <span className="font-medium text-foreground">Regime: </span>
                {readiness.regime}
                {readiness.country ? ` (${readiness.country})` : ""}
              </p>
            ) : null}
            {readiness.blockers && readiness.blockers.length > 0 ? (
              <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
                <span className="font-medium">Blockers before live: </span>
                {readiness.blockers.join("; ")}.
              </div>
            ) : null}
            {readiness.next_actions && readiness.next_actions.length > 0 ? (
              <p className="text-sm text-muted-foreground">
                <span className="font-medium text-foreground">
                  Next actions:{" "}
                </span>
                {readiness.next_actions.join("; ")}.
              </p>
            ) : null}
            {readiness.next_live_gates &&
            readiness.next_live_gates.length > 0 ? (
              <p className="text-sm text-muted-foreground">
                <span className="font-medium text-foreground">
                  Next live gates:{" "}
                </span>
                {readiness.next_live_gates.join(", ")}.
              </p>
            ) : null}
            {readiness.disclaimer ? (
              <p className="text-xs leading-relaxed text-muted-foreground">
                {readiness.disclaimer}
              </p>
            ) : null}
            {readiness.checks.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No checks reported yet.
              </p>
            ) : (
              <ul className="divide-y divide-border">
                {readiness.checks.map((check) => {
                  const meta = readinessMeta(check.status);
                  return (
                    <li
                      key={check.key}
                      className="flex items-start justify-between gap-3 py-3"
                    >
                      <span className="flex items-start gap-2 text-sm">
                        <meta.Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                        <span>
                          <span className="font-medium">{check.label}</span>
                          {check.detail ? (
                            <span className="block text-muted-foreground">
                              {check.detail}
                            </span>
                          ) : null}
                        </span>
                      </span>
                      <Badge variant={meta.variant}>{meta.label}</Badge>
                    </li>
                  );
                })}
              </ul>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

/* ------------------------------------------------------------------ */
/* Demo scenarios                                                      */
/* ------------------------------------------------------------------ */

export function DemoScenariosCard({
  demo,
  loading,
  error,
}: {
  demo: DemoScenarios | null;
  loading: boolean;
  error: string;
}) {
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2">
            <Sparkles className="size-5 text-primary" />
            Demo scenarios
          </CardTitle>
          <Badge variant="warning">Demo</Badge>
        </div>
        <CardDescription>
          Scripted calls to hear the receptionist before any live
          number is involved. Demo calls never touch real patients
          {demo?.country
            ? ` — shown for ${getCountryPreset(demo.country).label}${
                typeof demo.locale?.language === "string"
                  ? ` (${demo.locale.language})`
                  : ""
              }, with no PHI.`
            : "."}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <FormError>{error}</FormError>
        {loading && !demo ? (
          <LoadingLine label="Loading demo scenarios…" />
        ) : !demo || demo.scenarios.length === 0 ? (
          error ? null : (
            <EmptyState
              title="No demo scenarios yet"
              description="Demo scenarios will appear here when the backend publishes them."
            />
          )
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2">
            {demo.scenarios.map((scenario, i) => (
              <li
                key={scenario.id ?? scenario.key ?? i}
                className="rounded-lg border border-border p-4"
              >
                <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                  {scenario.title}
                  {scenario.language ? (
                    <Badge variant="secondary">{scenario.language}</Badge>
                  ) : null}
                </p>
                {scenario.description ? (
                  <p className="mt-1 text-sm text-muted-foreground">
                    {scenario.description}
                  </p>
                ) : null}
                {scenario.expected_outcome ? (
                  <p className="mt-2 text-xs font-medium text-muted-foreground">
                    Expected outcome: {humaniseKey(scenario.expected_outcome)}
                  </p>
                ) : null}
                {scenario.proof_points && scenario.proof_points.length > 0 ? (
                  <ul className="mt-2 space-y-1 text-sm text-muted-foreground">
                    {scenario.proof_points.map((point) => (
                      <li key={point} className="flex gap-2">
                        <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-accent" />
                        {point}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
