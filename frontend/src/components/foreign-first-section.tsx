/**
 * Landing-page foreign-first section: US/UK (plus CA/AU/UAE)
 * practices losing patients after hours, an explicitly
 * illustrative $/£ missed-call example, proposed foreign pricing
 * and compliance honesty.
 *
 * Honesty rules: foreign prices are PROPOSED — pending approval,
 * never a confirmed offer (only India pricing is approved). No
 * testimonials, logos or compliance claims: the demo runs on
 * scripted scenarios with no PHI, and live use only starts after
 * the practice's BAA (US) / DPA (UK) and telecom/number checks.
 * Prices come from country-presets.ts so this page and the growth
 * dashboard can never quote different numbers.
 */
import {
  Calculator,
  Clock3,
  Globe2,
  MoonStar,
  PhoneCall,
  ShieldCheck,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  COUNTRY_PRESETS,
  formatMoney,
  getCountryPreset,
} from "@/lib/country-presets";

const WHY = [
  {
    icon: MoonStar,
    title: "After-hours and weekend capture",
    body: "The calls you miss at 7 pm, on Saturday, or during lunch are usually new patients comparing practices. The receptionist answers, offers real open slots and books them — instead of sending them to voicemail and your competitor.",
  },
  {
    icon: PhoneCall,
    title: "Front-desk overflow, handled",
    body: "When the desk is with a patient in the room, the phone still gets answered. Booking, rescheduling, hours, fees and directions are handled from your practice's own details; anything outside booking is handed to a human with the transcript.",
  },
  {
    icon: Clock3,
    title: "Ready before you open",
    body: "Overnight bookings, callback lists and reminders are waiting in the dashboard in the morning, so the day starts with a fuller diary instead of a voicemail backlog.",
  },
];

export function ForeignFirstSection() {
  const us = getCountryPreset("US");
  const uk = getCountryPreset("UK");
  const india = getCountryPreset("IN");
  const foreign = COUNTRY_PRESETS.filter(
    (preset) => preset.pricingStatus !== "approved",
  );

  return (
    <section id="international" className="border-b border-border">
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <Badge variant="secondary" className="mb-4">
          <Globe2 className="mr-1 size-3" />
          Now demoing for US &amp; UK practices
        </Badge>
        <h2 className="max-w-3xl text-3xl font-bold tracking-tight">
          For US and UK practices that lose patients after hours
        </h2>
        <p className="mt-3 max-w-2xl text-muted-foreground">
          Also demoing for Canada, Australia and the UAE, with India as
          our home market. Same receptionist, local currency math, and
          a demo you can hear before any live number or patient data
          is involved. No testimonials and no borrowed logos — judge
          it on the demo and the arithmetic.
        </p>

        <div className="mt-10 grid gap-4 md:grid-cols-3">
          {WHY.map((item) => (
            <Card key={item.title}>
              <CardHeader>
                <span className="mb-1 flex size-10 items-center justify-center rounded-lg bg-secondary text-secondary-foreground">
                  <item.icon className="size-5" />
                </span>
                <CardTitle as="h3" className="text-base">{item.title}</CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-sm leading-relaxed text-muted-foreground">
                  {item.body}
                </p>
              </CardContent>
            </Card>
          ))}
        </div>

        <div className="mt-4 grid gap-4 lg:grid-cols-5">
          {/* Illustrative ROI, $ and £ */}
          <Card className="border-primary lg:col-span-2">
            <CardHeader>
              <span className="mb-1 flex size-10 items-center justify-center rounded-lg bg-secondary text-secondary-foreground">
                <Calculator className="size-5" />
              </span>
              <CardTitle as="h3">An illustrative example</CardTitle>
              <CardDescription>
                Ordinary inputs, shown so you can redo it with yours.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ol className="space-y-3 text-sm leading-relaxed">
                <li>
                  <strong>US:</strong> 5 missed calls a day × 22 working
                  days = <strong>110</strong> missed calls a month.
                </li>
                <li>
                  If <strong>30%</strong> become appointments, that is{" "}
                  <strong>33</strong> recovered bookings.
                </li>
                <li>
                  At a conservative <strong>$350</strong> average appointment value,
                  recovered revenue is <strong>$11,550</strong> a month —
                  minus the proposed $497 first-month fee,{" "}
                  <strong>$11,053</strong> illustrative net before setup,
                  call charges and taxes.
                </li>
                <li>
                  <strong>UK:</strong> 4 missed calls a day × 22 days at
                  30% is about 26 bookings; at <strong>£250</strong>{" "}
                  average appointment value that is <strong>£6,600</strong>{" "}
                  recovered, or <strong>£6,203</strong> after the
                  proposed £397 first-month fee.
                </li>
              </ol>
              <p className="mt-5 rounded-lg bg-muted p-3 text-sm leading-relaxed text-muted-foreground">
                This example is illustrative, not a guarantee and not a
                promise. Your practice may miss two calls a day or
                twenty, and your own case value is yours to enter in the
                dashboard ROI calculator.
              </p>
            </CardContent>
          </Card>

          {/* Proposed foreign pricing + compliance honesty */}
          <div className="flex flex-col gap-4 lg:col-span-3">
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle as="h3">International pricing</CardTitle>
                  <Badge variant="warning">
                    Proposed pricing — pending approval
                  </Badge>
                </div>
                <CardDescription>
                  These foreign prices are proposed and pending
                  approval — not yet a confirmed offer. They are shown
                  so you can judge the math; the confirmed price is
                  agreed in writing before anything goes live.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <ul className="divide-y divide-border text-sm">
                  {foreign.map((preset) => (
                    <li
                      key={preset.code}
                      className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                    >
                      <span className="font-medium">
                        {preset.label}{" "}
                        <span className="font-normal text-muted-foreground">
                          ({preset.currency})
                        </span>
                      </span>
                      <span className="flex items-center gap-2">
                        <span>
                          {preset.currency === "USD" ||
                          preset.currency === "GBP"
                            ? `${formatMoney(preset.setupFee, preset)} setup + ${formatMoney(preset.firstMonthFee, preset)} first month`
                            : `${preset.currency} ${preset.setupFee.toLocaleString(preset.locale)} setup + ${preset.currency} ${preset.firstMonthFee.toLocaleString(preset.locale)} first month`}
                        </span>
                        <Badge variant="warning">Proposed</Badge>
                      </span>
                    </li>
                  ))}
                  <li className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                    <span className="font-medium">
                      India{" "}
                      <span className="font-normal text-muted-foreground">
                        (INR)
                      </span>
                    </span>
                    <span className="flex items-center gap-2">
                      <span>
                        {formatMoney(india.setupFee, india)} setup +{" "}
                        {formatMoney(india.firstMonthFee, india)} per month
                      </span>
                      <Badge variant="success">Approved pricing</Badge>
                    </span>
                  </li>
                </ul>
                <p className="mt-4 text-sm leading-relaxed text-muted-foreground">
                  US example: {formatMoney(us.setupFee, us)} setup +{" "}
                  {formatMoney(us.firstMonthFee, us)} first month. UK
                  example: {formatMoney(uk.setupFee, uk)} setup +{" "}
                  {formatMoney(uk.firstMonthFee, uk)} first month. Both
                  proposed — pending approval.
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <span className="mb-1 flex size-10 items-center justify-center rounded-lg bg-secondary text-secondary-foreground">
                  <ShieldCheck className="size-5" />
                </span>
                <CardTitle as="h3" className="text-base">
                  Compliance, stated plainly
                </CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="space-y-3 text-sm leading-relaxed text-muted-foreground">
                  <li>
                    <strong className="text-foreground">
                      Demo first, no PHI.
                    </strong>{" "}
                    Demos run on scripted scenarios with no PHI and no
                    real patient data, so you can hear exactly how it
                    books, escalates emergencies and hands off to a
                    human.
                  </li>
                  <li>
                    <strong className="text-foreground">
                      Live only after the paperwork.
                    </strong>{" "}
                    Live patient calls start only after your
                    practice&apos;s BAA (US) or DPA (UK) is signed and
                    the telecom and phone-number checks for your
                    country pass. Until then it stays demo-only.
                  </li>
                  <li>
                    <strong className="text-foreground">
                      No compliance claims we have not earned.
                    </strong>{" "}
                    We do not claim certifications we do not hold. The
                    readiness checks in the dashboard show, per country,
                    what is ready, what blocks going live and what
                    happens next.
                  </li>
                </ul>
              </CardContent>
            </Card>
          </div>
        </div>
      </div>
    </section>
  );
}
