import Link from "next/link";
import {
  ArrowRight,
  BellRing,
  CalendarCheck2,
  Check,
  Clock3,
  MessageSquareText,
  Mic,
  PhoneCall,
  ShieldCheck,
  Sparkles,
  Stethoscope,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { TrustPilotSection } from "@/components/trust-pilot-section";
import { ForeignFirstSection } from "@/components/foreign-first-section";
import { BRAND_NAME } from "@/lib/brand";

const FEATURES = [
  {
    icon: PhoneCall,
    title: "Every call answered, 24×7",
    body: "A patient who calls at 9 pm or on a Sunday hears a helpful voice, not a busy tone. The AI receptionist picks up every time — including when the front desk is with another patient.",
  },
  {
    icon: CalendarCheck2,
    title: "Books, reschedules, cancels",
    body: "Patients book by phone in plain language. The receptionist checks the doctor's real diary, offers free slots and confirms — and never double-books.",
  },
  {
    icon: MessageSquareText,
    title: "Answers clinic questions",
    body: "Hours, doctors, fees, address, services — answered from your clinic's own details, never invented. Hindi and Hinglish included.",
  },
  {
    icon: BellRing,
    title: "Reminders that cut no-shows",
    body: "Every booking gets a reminder before the appointment, automatically. Fewer empty chairs, fuller days.",
  },
  {
    icon: ShieldCheck,
    title: "Your clinic's data stays yours",
    body: "Bookings and call transcripts live in your own database, isolated per clinic. Every change is written to an audit trail your owner can read.",
  },
  {
    icon: Clock3,
    title: "Your front desk gets its day back",
    body: "Booking, cancelling and “what time do you close?” stop eating staff time. The phone stops ringing off the hook at the desk.",
  },
];

const STEPS = [
  {
    n: "1",
    title: "A patient calls your clinic number",
    body: "They dial the number you already publish — an Indian number patients can call at local rates.",
  },
  {
    n: "2",
    title: "The AI receptionist talks with them",
    body: "It listens, understands the request in Hindi, Hinglish or English, and can be interrupted mid-sentence, like a real conversation.",
  },
  {
    n: "3",
    title: "The booking lands in your dashboard",
    body: "You see the appointment, the call transcript and the outcome — and the patient gets a reminder before they come in.",
  },
];

const FAQS = [
  {
    q: "What does it cost?",
    a: "₹5,000 per month per clinic, plus a one-time setup of ₹15,000. That covers the AI receptionist, the dashboard and reminders. Phone-call charges are separate and small — roughly ₹6–7 for a 3-minute call — and the clinic's own phone number is about ₹200 a month.",
  },
  {
    q: "Will it double-book my doctors?",
    a: "No. Bookings are checked against the doctor's diary inside a single database transaction, and two bookings for the same doctor can never overlap. Back-to-back slots are fine; different doctors at the same time are fine.",
  },
  {
    q: "What languages does it speak?",
    a: "Hindi, Hinglish and English. The voice is built for Indian phone audio, so it handles the way patients actually talk — including switching between Hindi and English mid-sentence.",
  },
  {
    q: "What happens when the AI cannot help?",
    a: "It says so plainly instead of guessing, and the full call transcript is saved in your dashboard so your staff can follow up. Nothing is booked without the patient confirming it.",
  },
  {
    q: "Do I need new hardware or a new phone number?",
    a: "No new hardware. Your clinic gets its own Indian phone number for the receptionist, and your existing number keeps working as it does today.",
  },
  {
    q: "Is my patients' data safe?",
    a: "Each clinic's data is isolated from every other clinic at the database level, logins are per-clinic with roles for owner, doctor and receptionist, and every booking change is audited. Patient data is never sold or shared.",
  },
];

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="sticky top-0 z-40 border-b border-border bg-background/80 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link href="/" className="flex items-center gap-2 font-semibold">
            <span className="flex size-9 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <Stethoscope className="size-5" aria-hidden="true" />
            </span>
            {BRAND_NAME}
          </Link>
          <nav aria-label="Sections" className="hidden items-center gap-6 text-sm text-muted-foreground md:flex">
            <a href="#features" className="hover:text-foreground">
              Features
            </a>
            <a href="#how" className="hover:text-foreground">
              How it works
            </a>
            <a href="#international" className="hover:text-foreground">
              US &amp; UK
            </a>
            <a href="#trust" className="hover:text-foreground">
              Trust &amp; pilot
            </a>
            <a href="#pricing" className="hover:text-foreground">
              Pricing
            </a>
            <a href="#faq" className="hover:text-foreground">
              FAQ
            </a>
          </nav>
          <Button asChild>
            <Link href="/login">Sign in to dashboard</Link>
          </Button>
        </div>
      </header>

      <main>
        {/* Hero */}
        <section className="mx-auto max-w-6xl px-4 pb-16 pt-16 sm:px-6 sm:pt-24">
          <div className="max-w-3xl">
            <Badge variant="secondary" className="mb-4">
              <Sparkles className="mr-1 size-3" />
              Now demoing for US &amp; UK practices — India is our home market
            </Badge>
            <h1 className="text-4xl font-bold leading-tight tracking-tight sm:text-5xl">
              Every patient call answered.{" "}
              <span className="text-primary">Every appointment booked.</span>
            </h1>
            <p className="mt-5 text-lg leading-relaxed text-muted-foreground">
              An AI receptionist that picks up your practice&apos;s phone
              around the clock — after hours, weekends and front-desk
              overflow included — books appointments into your real
              diary, answers questions and sends reminders. Demoing
              now for US and UK practices (proposed pricing, pending
              approval), with Hindi, Hinglish and English for India.
              No missed calls, no missed patients.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Button size="lg" asChild>
                <Link href="/login">
                  Open your dashboard
                  <ArrowRight />
                </Link>
              </Button>
              <Button size="lg" variant="outline" asChild>
                <a href="#pricing">See pricing</a>
              </Button>
            </div>
            <div className="mt-10 grid max-w-xl grid-cols-3 gap-4">
              {[
                ["24×7", "call answering"],
                ["$497*", "proposed US first month"],
                ["0", "double-bookings"],
              ].map(([stat, label]) => (
                <div key={label}>
                  <p className="text-2xl font-bold text-primary">{stat}</p>
                  <p className="text-sm text-muted-foreground">{label}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Features */}
        <section id="features" className="border-y border-border bg-muted/50">
          <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
            <h2 className="text-3xl font-bold tracking-tight">
              A front desk that never goes home
            </h2>
            <p className="mt-3 max-w-2xl text-muted-foreground">
              The receptionist does the phone work your staff does today —
              only it never takes a lunch break, never puts a patient on
              hold, and never forgets a reminder.
            </p>
            <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {FEATURES.map((f) => (
                <Card key={f.title}>
                  <CardHeader>
                    <span className="mb-1 flex size-10 items-center justify-center rounded-lg bg-secondary text-secondary-foreground">
                      <f.icon className="size-5" />
                    </span>
                    <CardTitle as="h3">{f.title}</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <p className="text-sm leading-relaxed text-muted-foreground">
                      {f.body}
                    </p>
                  </CardContent>
                </Card>
              ))}
            </div>
          </div>
        </section>

        {/* How it works */}
        <section id="how" className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <h2 className="text-3xl font-bold tracking-tight">How it works</h2>
          <div className="mt-10 grid gap-4 md:grid-cols-3">
            {STEPS.map((s) => (
              <Card key={s.n}>
                <CardHeader>
                  <span className="flex size-10 items-center justify-center rounded-full bg-primary text-lg font-bold text-primary-foreground">
                    {s.n}
                  </span>
                  <CardTitle as="h3">{s.title}</CardTitle>
                </CardHeader>
                <CardContent>
                  <p className="text-sm leading-relaxed text-muted-foreground">
                    {s.body}
                  </p>
                </CardContent>
              </Card>
            ))}
          </div>
          <p className="mt-8 flex items-center gap-2 text-sm text-muted-foreground">
            <Mic className="size-4" />
            Built on open-source voice technology, with Hindi-first speech
            recognition and natural Indian voices.
          </p>
        </section>

        {/* Foreign-first: US/UK after-hours, illustrative $/£ math,
            proposed pricing and compliance honesty */}
        <ForeignFirstSection />

        {/* ROI, trust, safety & pilot proof (India) */}
        <TrustPilotSection />

        {/* Pricing */}
        <section id="pricing" className="border-b border-border">
          <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
            <h2 className="text-3xl font-bold tracking-tight">
              India pricing (approved)
            </h2>
            <p className="mt-3 max-w-2xl text-muted-foreground">
              One flat price per clinic in India — the approved offer.
              International prices above are proposed and pending
              approval. No per-minute platform rent, no surprise bills.
            </p>
            <div className="mt-10 grid gap-4 md:grid-cols-2">
              <Card className="border-primary">
                <CardHeader>
                  <CardTitle as="h3">Clinic plan</CardTitle>
                  <p className="text-sm text-muted-foreground">
                    For one clinic, all features included.
                  </p>
                </CardHeader>
                <CardContent>
                  <p className="text-4xl font-bold">
                    ₹5,000
                    <span className="text-base font-normal text-muted-foreground">
                      {" "}
                      / month
                    </span>
                  </p>
                  <p className="mt-2 text-sm text-muted-foreground">
                    Plus a one-time setup of ₹15,000.
                  </p>
                  <ul className="mt-6 space-y-3 text-sm">
                    {[
                      "24×7 AI call answering in Hindi, Hinglish & English",
                      "Booking, rescheduling & cancellation by phone",
                      "Clinic dashboard: appointments, call logs, audit trail",
                      "Automatic appointment reminders",
                      "Your clinic's own Indian phone number",
                      "Per-clinic settings: doctors, hours, fees, timezone",
                    ].map((item) => (
                      <li key={item} className="flex gap-2">
                        <Check className="mt-0.5 size-4 shrink-0 text-accent" />
                        {item}
                      </li>
                    ))}
                  </ul>
                  <Button className="mt-8 w-full" size="lg" asChild>
                    <Link href="/login">Sign in to dashboard</Link>
                  </Button>
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle as="h3">What the price does not include</CardTitle>
                  <p className="text-sm text-muted-foreground">
                    Billed at cost, on top of the plan.
                  </p>
                </CardHeader>
                <CardContent>
                  <ul className="space-y-3 text-sm">
                    {[
                      "Phone-call charges — about ₹6–7 for a 3-minute call",
                      "Clinic phone number — about ₹200 a month",
                      "SMS reminders, if your clinic uses them instead of WhatsApp",
                    ].map((item) => (
                      <li key={item} className="flex gap-2">
                        <Check className="mt-0.5 size-4 shrink-0 text-accent" />
                        {item}
                      </li>
                    ))}
                  </ul>
                  <p className="mt-6 text-sm leading-relaxed text-muted-foreground">
                    The setup covers getting your clinic&apos;s doctors,
                    hours and phone number configured, and a test call to
                    prove the receptionist answers and books correctly
                    before patients ever hear it.
                  </p>
                </CardContent>
              </Card>
            </div>
          </div>
        </section>

        {/* FAQ */}
        <section id="faq" className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <h2 className="text-3xl font-bold tracking-tight">
            Frequently asked questions
          </h2>
          <div className="mt-8 space-y-3">
            {FAQS.map((f) => (
              <details
                key={f.q}
                className="group rounded-xl border border-border bg-card px-5 py-4"
              >
                <summary className="cursor-pointer list-none font-medium">
                  {f.q}
                </summary>
                <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
                  {f.a}
                </p>
              </details>
            ))}
          </div>
        </section>
      </main>

      <footer className="border-t border-border">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-8 text-sm text-muted-foreground sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <p className="flex items-center gap-2">
            <Stethoscope className="size-4" aria-hidden="true" />
            {BRAND_NAME} — built with open-source tools.
          </p>
          <p>
            Prices are the current offer and may change; the setup call
            confirms the final price before anything goes live.
          </p>
        </div>
      </footer>
    </div>
  );
}
