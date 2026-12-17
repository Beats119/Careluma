"use client";

/**
 * Growth page (v2 + foreign-first): missed-call ROI estimate with
 * a country/currency selector (US default, India backup), the
 * owner digest, per-country compliance readiness and demo
 * scenarios.
 *
 * Each section loads independently: if one backend route is not
 * available yet, the others still render and the failed card says
 * so honestly instead of blanking the page or showing invented
 * numbers. Compliance readiness falls back to the legacy
 * /api/readiness route if the country route is not live yet.
 * Foreign pricing stays labelled proposed/pending approval in the
 * ROI card; only India pricing is approved.
 */
import * as React from "react";
import { TrendingUp } from "lucide-react";
import {
  DEFAULT_ROI_INPUTS,
  DemoScenariosCard,
  OwnerDigestCard,
  ReadinessCard,
  RoiCard,
} from "@/components/growth-cards";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";
import { DEFAULT_COUNTRY, type CountryCode } from "@/lib/country-presets";
import type {
  DemoScenarios,
  GrowthRoi,
  GrowthRoiInputs,
  OwnerDigest,
  Readiness,
} from "@/lib/types";

function errorMessage(reason: unknown, fallback: string): string {
  return reason instanceof Error && reason.message ? reason.message : fallback;
}

export default function GrowthPage() {
  const [country, setCountry] = React.useState<CountryCode>(DEFAULT_COUNTRY);

  const [roi, setRoi] = React.useState<GrowthRoi | null>(null);
  const [roiLoading, setRoiLoading] = React.useState(true);
  const [roiError, setRoiError] = React.useState("");

  const [digest, setDigest] = React.useState<OwnerDigest | null>(null);
  const [digestLoading, setDigestLoading] = React.useState(true);
  const [digestError, setDigestError] = React.useState("");

  const [readiness, setReadiness] = React.useState<Readiness | null>(null);
  const [readinessLoading, setReadinessLoading] = React.useState(true);
  const [readinessError, setReadinessError] = React.useState("");

  const [demo, setDemo] = React.useState<DemoScenarios | null>(null);
  const [demoLoading, setDemoLoading] = React.useState(true);
  const [demoError, setDemoError] = React.useState("");

  const loadRoi = React.useCallback(async (inputs: GrowthRoiInputs) => {
    setRoiLoading(true);
    setRoiError("");
    try {
      setRoi(await api.getGrowthRoi(inputs));
    } catch (e) {
      setRoiError(
        `Could not calculate the ROI estimate: ${errorMessage(e, "request failed")}`,
      );
    } finally {
      setRoiLoading(false);
    }
  }, []);

  /** Compliance + demo follow the selected country. */
  const loadCountrySections = React.useCallback(
    async (nextCountry: CountryCode) => {
      setReadinessLoading(true);
      setDemoLoading(true);
      const [readinessResult, demoResult] = await Promise.allSettled([
        // Prefer the per-country compliance route; fall back to
        // the legacy readiness route while it rolls out.
        api
          .getComplianceReadiness(nextCountry)
          .catch(() => api.getReadiness()),
        api.getDemoScenarios(nextCountry),
      ]);
      if (readinessResult.status === "fulfilled") {
        setReadiness(readinessResult.value);
        setReadinessError("");
      } else {
        setReadiness(null);
        setReadinessError(
          `Readiness checks unavailable: ${errorMessage(readinessResult.reason, "request failed")}. Treat this practice as not live-ready until they report.`,
        );
      }
      setReadinessLoading(false);

      if (demoResult.status === "fulfilled") {
        setDemo(demoResult.value);
        setDemoError("");
      } else {
        setDemo(null);
        setDemoError(
          `Demo scenarios unavailable: ${errorMessage(demoResult.reason, "request failed")}`,
        );
      }
      setDemoLoading(false);
    },
    [],
  );

  React.useEffect(() => {
    void loadRoi(DEFAULT_ROI_INPUTS);
    void loadCountrySections(DEFAULT_COUNTRY);

    let cancelled = false;
    api
      .getOwnerDigest()
      .then((value) => {
        if (!cancelled) setDigest(value);
      })
      .catch((e: unknown) => {
        if (!cancelled) {
          setDigestError(
            `Owner digest unavailable: ${errorMessage(e, "request failed")}`,
          );
        }
      })
      .finally(() => {
        if (!cancelled) setDigestLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [loadRoi, loadCountrySections]);

  function handleCountryChange(nextCountry: CountryCode) {
    setCountry(nextCountry);
    void loadCountrySections(nextCountry);
    // The ROI card itself recalculates with the new preset via
    // onRecalculate, so no second ROI call is needed here.
  }

  const modeBadge = readiness ? (
    readiness.live_ready && !readiness.demo_mode ? (
      <Badge variant="success">Live-ready</Badge>
    ) : readiness.demo_mode ? (
      <Badge variant="warning">Demo mode — not live</Badge>
    ) : (
      <Badge variant="secondary">Not live-ready</Badge>
    )
  ) : (
    <Badge variant="secondary">Checking mode…</Badge>
  );

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight">
            <TrendingUp className="size-6 text-primary" />
            Growth
          </h1>
          <p className="mt-1 max-w-2xl text-muted-foreground">
            What missed calls cost, what the receptionist protected
            today, and whether this practice is actually ready to go
            live. Foreign-first (US/UK and friends) with India as the
            backup market. Estimates are labelled as estimates, demo
            data as demo, and proposed foreign pricing as proposed.
          </p>
        </div>
        {modeBadge}
      </div>

      <RoiCard
        roi={roi}
        loading={roiLoading}
        error={roiError}
        country={country}
        onCountryChange={handleCountryChange}
        onRecalculate={(inputs) => void loadRoi(inputs)}
      />
      <OwnerDigestCard
        digest={digest}
        loading={digestLoading}
        error={digestError}
      />
      <div className="grid items-start gap-6 xl:grid-cols-2">
        <ReadinessCard
          readiness={readiness}
          loading={readinessLoading}
          error={readinessError}
        />
        <DemoScenariosCard demo={demo} loading={demoLoading} error={demoError} />
      </div>
    </div>
  );
}
