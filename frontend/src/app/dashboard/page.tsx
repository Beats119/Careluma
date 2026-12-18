"use client";

import * as React from "react";
import Link from "next/link";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, formatWhen } from "@/lib/api";
import type { Appointment, CallLog, ClinicSettings } from "@/lib/types";
import { formatDate, statusBadge } from "@/components/billing-card";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { FormError } from "@/components/ui/form";

const PIE_COLORS = ["#0d9488", "#4f46e5", "#d97706", "#e11d48", "#78716c"];

function dayKey(iso: string): string {
  return iso.slice(0, 10);
}

export function SubscriptionCard({
  settings,
}: {
  settings: ClinicSettings;
}) {
  const active = settings.subscription_status === "active";
  const pastDue = settings.subscription_status === "past_due";
  return (
    <Card>
      <CardHeader>
        <CardTitle>Subscription</CardTitle>
        <CardDescription>₹5,000 per month per clinic.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {statusBadge(settings.subscription_status)}
        {active ? (
          <p className="text-sm text-muted-foreground">
            Your subscription is active. Billing is managed through
            Razorpay.
          </p>
        ) : pastDue ? (
          <p className="text-sm text-muted-foreground">
            The last payment failed — service stays on during the 7-day
            grace period. Please renew before bookings are paused.
          </p>
        ) : settings.subscription_status === "not_configured" ? (
          <p className="text-sm text-muted-foreground">
            Subscriptions are not set up yet (Razorpay is not
            configured). Until then this clinic runs without a recorded
            payment — nothing is charged and no paid status is claimed.
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">
            Your subscription is {settings.subscription_status}. Open
            Billing to renew or check the payment history.
          </p>
        )}
        {settings.current_period_end ? (
          <p className="text-sm">
            <span className="font-medium">Next billing date: </span>
            {formatDate(settings.current_period_end)}
          </p>
        ) : null}
        <p className="text-sm">
          <span className="font-medium">Clinic phone: </span>
          {settings.plivo_number ?? settings.phone}
        </p>
        <p className="text-sm">
          <Link href="/dashboard/billing" className="text-primary underline">
            Manage billing →
          </Link>
        </p>
      </CardContent>
    </Card>
  );
}

export function OverviewCharts({
  appointments,
  calls,
}: {
  appointments: Appointment[];
  calls: CallLog[];
}) {
  const days = React.useMemo(() => {
    const counts = new Map<string, number>();
    for (let i = 13; i >= 0; i--) {
      const d = new Date();
      d.setDate(d.getDate() - i);
      counts.set(d.toISOString().slice(0, 10), 0);
    }
    for (const a of appointments) {
      const key = dayKey(a.start);
      if (counts.has(key)) counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return [...counts.entries()].map(([date, count]) => ({
      date: date.slice(5),
      bookings: count,
    }));
  }, [appointments]);

  const outcomes = React.useMemo(() => {
    const counts = new Map<string, number>();
    for (const c of calls) {
      counts.set(c.outcome || "unknown", (counts.get(c.outcome || "unknown") ?? 0) + 1);
    }
    return [...counts.entries()].map(([name, value]) => ({ name, value }));
  }, [calls]);

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Bookings — last 14 days</CardTitle>
          <CardDescription>
            Appointments per day, including cancelled ones.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div
            className="h-64"
            role="img"
            aria-label={`Bar chart of bookings per day for the last 14 days. Total: ${days.reduce((sum, d) => sum + d.bookings, 0)} bookings.`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={days}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e7e5e4" />
                <XAxis dataKey="date" tick={{ fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar dataKey="bookings" fill="#4f46e5" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Call outcomes</CardTitle>
          <CardDescription>
            What the receptionist&apos;s calls ended as.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {outcomes.length === 0 ? (
            <EmptyState
              title="No calls logged yet"
              description="Once patients start calling, every call's outcome shows up here."
            />
          ) : (
            <div
              className="h-64"
              role="img"
              aria-label={`Pie chart of call outcomes: ${outcomes.map((o) => `${o.name} ${o.value}`).join(", ")}.`}
            >
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={outcomes}
                    dataKey="value"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    outerRadius={90}
                    label={({ name, value }) => `${name}: ${value}`}
                  >
                    {outcomes.map((_, i) => (
                      <Cell
                        key={i}
                        fill={PIE_COLORS[i % PIE_COLORS.length]}
                      />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export default function OverviewPage() {
  const [settings, setSettings] = React.useState<ClinicSettings | null>(null);
  const [appointments, setAppointments] = React.useState<Appointment[]>([]);
  const [calls, setCalls] = React.useState<CallLog[]>([]);
  const [error, setError] = React.useState("");
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(() => {
    setLoading(true);
    setError("");
    Promise.all([
      api.getSettings(),
      api.listAppointments(),
      api.listCalls(),
    ])
      .then(([s, a, c]) => {
        setSettings(s);
        setAppointments(a);
        setCalls(c);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  if (loading || !settings) {
    return (
      <div className="flex flex-col gap-6">
        <h1 className="text-2xl font-bold tracking-tight">Overview</h1>
        {loading ? (
          <LoadingState label="Loading your clinic…" />
        ) : (
          <ErrorState
            title="Could not load your clinic"
            description={error || "Something went wrong while loading."}
            onRetry={load}
          />
        )}
      </div>
    );
  }

  const today = new Date().toISOString().slice(0, 10);
  const bookedToday = appointments.filter(
    (a) => a.status === "booked" && dayKey(a.start) === today,
  ).length;
  const bookedTotal = appointments.filter(
    (a) => a.status === "booked",
  ).length;
  const upcoming = appointments
    .filter((a) => a.status === "booked" && new Date(a.start) >= new Date())
    .sort((a, b) => a.start.localeCompare(b.start))
    .slice(0, 5);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{settings.name}</h1>
        <p className="text-muted-foreground">
          {settings.hours} · {settings.timezone}
        </p>
      </div>
      <FormError>{error}</FormError>
      <div className="grid gap-4 sm:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Booked today</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-bold">{bookedToday}</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Active bookings</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-bold">{bookedTotal}</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Calls logged</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-bold">{calls.length}</p>
          </CardContent>
        </Card>
      </div>
      <OverviewCharts appointments={appointments} calls={calls} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Coming up next</CardTitle>
            <CardDescription>Your next five booked appointments.</CardDescription>
          </CardHeader>
          <CardContent>
            {upcoming.length === 0 ? (
              <EmptyState
                title="Nothing booked yet"
                description="New bookings — by phone or from the Appointments page — show up here."
              />
            ) : (
              <ul className="space-y-3">
                {upcoming.map((a) => (
                  <li key={a.id} className="flex items-center justify-between gap-2 text-sm">
                    <span className="font-medium">{a.patient_name}</span>
                    <span className="text-muted-foreground">
                      {a.doctor} · {formatWhen(a.start, settings.timezone)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
        <SubscriptionCard settings={settings} />
      </div>
    </div>
  );
}
