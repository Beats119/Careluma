/**
 * Landing-page trust section (v2): the missed-call math as an
 * explicitly illustrative example, the safety boundaries, and the
 * 14-day pilot pass bar. No testimonials, logos or invented proof —
 * the pilot is how a clinic verifies the claims with its own calls.
 */
import {
  AlertTriangle,
  Calculator,
  CalendarCheck2,
  ClipboardCheck,
  HeartPulse,
  PhoneCall,
  ShieldCheck,
  Users,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

const SAFETY = [
  {
    icon: AlertTriangle,
    title: "Emergency escalation first",
    body: "If a caller describes an emergency, the receptionist stops trying to book, tells them to call 112 (or 108 for an ambulance where available) or go to the nearest hospital immediately, and flags the call for staff. Booking never comes before safety.",
  },
  {
    icon: HeartPulse,
    title: "A hard medical-advice boundary",
    body: "The receptionist books appointments and answers clinic questions — hours, doctors, fees, address. It does not diagnose, prescribe or give medical advice; symptom questions go to your doctor or a human.",
  },
  {
    icon: Users,
    title: "Human handoff, no guessing",
    body: "When it is unsure, the caller asks for a person, or something is outside booking, it says so plainly instead of guessing. The transcript lands in your dashboard for staff follow-up, and nothing is booked without the patient confirming it.",
  },
  {
    icon: CalendarCheck2,
    title: "No double-booking",
    body: "Every booking is checked against the doctor's real diary inside a single database transaction, so two appointments for the same doctor can never overlap. Back-to-back slots and different doctors at the same time still work.",
  },
  {
    icon: ShieldCheck,
    title: "Audit trail, privacy and PII redaction",
    body: "Each clinic's data is isolated at the database level, logins are per-clinic with owner, doctor and receptionist roles, and every booking change is written to an audit trail. Phone numbers are masked in lists and personal details (PII) are redacted from logs and analytics. Patient data is never sold or shared.",
  },
  {
    icon: PhoneCall,
    title: "Demo-first, no live-number promise",
    body: "You hear scripted demo calls first. No live number is promised or switched on until your clinic's Plivo approval is in place and the launch-readiness checks pass — telephony approval is the clinic's, and we do not shortcut it.",
  },
];

const PASS_BAR = [
  "At least 5 after-hours calls answered during the 14 days.",
  "At least 3 real bookings created from those calls.",
  "Zero double-bookings across the whole pilot, verified from the dashboard and audit trail.",
  "Your team confirms front-desk time was saved — bookings and callback lists ready before opening.",
  "Zero medical-advice or emergency-handling failures in the transcripts your staff review.",
  "A clear go / no-go decision on day 14. If the bar is missed, it does not roll out live.",
];

export function TrustPilotSection() {
  return (
    <section id="trust" className="border-y border-border bg-muted/50">
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <Badge variant="secondary" className="mb-4">
          ROI, trust &amp; safety
        </Badge>
        <h2 className="max-w-3xl text-3xl font-bold tracking-tight">
          The missed-call math — and the safety rules behind it
        </h2>
        <p className="mt-3 max-w-2xl text-muted-foreground">
          No testimonials, no borrowed logos. Here is the arithmetic, the
          boundaries the receptionist works inside, and how a short pilot
          proves it on your clinic&apos;s own calls.
        </p>

        <div className="mt-10 grid gap-4 lg:grid-cols-5">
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
                  <strong>5 missed calls a day</strong> × 26 working days
                  = <strong>130</strong> missed calls a month.
                </li>
                <li>
                  If <strong>30%</strong> of those become appointments,
                  that is <strong>39</strong> recovered bookings.
                </li>
                <li>
                  At an <strong>₹800</strong> average appointment value,
                  recovered revenue is <strong>₹31,200</strong> a month.
                </li>
                <li>
                  Minus the <strong>₹5,000</strong> monthly fee:{" "}
                  <strong>₹26,200</strong> net, before phone-call charges,
                  taxes and the one-time setup fee.
                </li>
                <li>
                  Break-even is <strong>7 bookings a month</strong> at
                  that average value — everything above that is upside.
                </li>
              </ol>
              <p className="mt-5 rounded-lg bg-muted p-3 text-sm leading-relaxed text-muted-foreground">
                This example is illustrative, not a guarantee and not a
                promise. Your clinic may miss two calls a day or twenty.
                The dashboard ROI calculator uses your inputs, and the
                pilot measures your real numbers.
              </p>
            </CardContent>
          </Card>

          <div className="grid gap-4 sm:grid-cols-2 lg:col-span-3">
            {SAFETY.map((item) => (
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
        </div>

        <Card className="mt-4">
          <CardHeader>
            <span className="mb-1 flex size-10 items-center justify-center rounded-lg bg-secondary text-secondary-foreground">
              <ClipboardCheck className="size-5" />
            </span>
            <CardTitle as="h3">The 14-day pilot pass bar</CardTitle>
            <CardDescription>
              Agreed in writing before the pilot starts, measured from
              your dashboard, transcripts and audit trail — not from our
              say-so.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="grid gap-x-8 gap-y-3 text-sm leading-relaxed sm:grid-cols-2">
              {PASS_BAR.map((item) => (
                <li key={item} className="flex gap-2">
                  <ClipboardCheck className="mt-0.5 size-4 shrink-0 text-accent" />
                  {item}
                </li>
              ))}
            </ul>
            <p className="mt-5 text-sm leading-relaxed text-muted-foreground">
              The pilot starts demo-first on scripted scenarios. Live
              patient calls only begin after your clinic&apos;s Plivo
              approval and the readiness checks pass, so the pass bar is
              judged on real handling — never on a sales claim.
            </p>
          </CardContent>
        </Card>
      </div>
    </section>
  );
}
