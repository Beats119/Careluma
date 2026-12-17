/**
 * Billing card (Step 4: Razorpay Subscriptions).
 *
 * Shows the current offer (₹5,000/month + ₹15,000 one-time setup),
 * the stored subscription status, the next billing date, and the
 * payment history (stored Razorpay webhook events). The Subscribe
 * action starts the real Razorpay checkout when billing is
 * configured; when it is not configured the card says so honestly
 * and offers no fake checkout.
 */
import * as React from "react";
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { FormError } from "@/components/ui/form";
import type { BillingInfo, ClinicSettings } from "@/lib/types";

export type SubscriptionStatus = ClinicSettings["subscription_status"];

export function formatPaise(paise: number): string {
  return `₹${(paise / 100).toLocaleString("en-IN")}`;
}

const STATUS_META: Record<
  SubscriptionStatus,
  { label: string; variant: "success" | "warning" | "destructive" | "secondary" }
> = {
  active: { label: "Active", variant: "success" },
  past_due: { label: "Past due", variant: "warning" },
  cancelled: { label: "Cancelled", variant: "destructive" },
  expired: { label: "Expired", variant: "destructive" },
  created: { label: "Awaiting payment", variant: "secondary" },
  not_configured: { label: "Billing not configured", variant: "warning" },
};

export function statusBadge(status: SubscriptionStatus) {
  const meta = STATUS_META[status];
  return <Badge variant={meta.variant}>{meta.label}</Badge>;
}

/** Human-readable name for a stored Razorpay event type. */
export function eventLabel(eventType: string): string {
  return (
    {
      "subscription.activated": "Subscription activated",
      "subscription.charged": "Payment charged",
      "subscription.cancelled": "Subscription cancelled",
      "subscription.completed": "Subscription completed",
      "payment.failed": "Payment failed",
      "payment.captured": "Payment captured",
    }[eventType] ?? eventType
  );
}

export function formatDate(iso: string | null): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(new Date(iso));
}

export function BillingCard({
  billing,
  onSubscribe,
  subscribing,
  subscribeError,
  checkoutUrl,
}: {
  billing: BillingInfo;
  onSubscribe: () => void;
  subscribing: boolean;
  subscribeError: string;
  checkoutUrl: string | null;
}) {
  const canSubscribe =
    billing.configured &&
    (billing.status === "not_configured" ||
      billing.status === "cancelled" ||
      billing.status === "expired");
  return (
    <Card>
      <CardHeader>
        <CardTitle>Billing</CardTitle>
        <CardDescription>
          {billing.plan_name} — {formatPaise(billing.plan_amount_paise)} per
          month, plus a {formatPaise(billing.setup_fee_paise)} one-time
          setup fee. Payments go through Razorpay (UPI AutoPay supported).
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          {statusBadge(billing.status)}
          {billing.subscription_id ? (
            <span className="text-sm text-muted-foreground">
              Subscription: {billing.subscription_id}
            </span>
          ) : null}
        </div>

        {billing.status === "past_due" ? (
          <p className="text-sm text-muted-foreground">
            The last payment failed. Service stays on during the{" "}
            {billing.grace_days}-day grace period
            {billing.grace_until
              ? `, until ${formatDate(billing.grace_until)}`
              : ""}{" "}
            — please renew before then so bookings are not paused.
          </p>
        ) : null}

        {billing.status === "active" ? (
          <p className="text-sm text-muted-foreground">
            Your subscription is active. Billing is managed through
            Razorpay.
          </p>
        ) : null}

        <dl className="grid gap-1 text-sm sm:grid-cols-2">
          <div>
            <dt className="font-medium">Next billing date</dt>
            <dd className="text-muted-foreground">
              {formatDate(billing.current_period_end)}
            </dd>
          </div>
          <div>
            <dt className="font-medium">Billing enforced</dt>
            <dd className="text-muted-foreground">
              {billing.billing_enforced
                ? "Yes — unpaid clinics are paused"
                : "No — demo mode, clinics run ungated"}
            </dd>
          </div>
        </dl>

        {!billing.configured ? (
          <p className="text-sm text-muted-foreground">
            Billing is not configured yet — Razorpay keys are not set up.
            Contact the clinic owner to set up Razorpay; nothing is
            charged and no paid status is claimed until then.
          </p>
        ) : null}

        {canSubscribe ? (
          <div>
            <Button onClick={onSubscribe} disabled={subscribing}>
              {subscribing
                ? "Starting checkout…"
                : `Subscribe — ${formatPaise(billing.plan_amount_paise)}/month`}
            </Button>
            <p className="mt-2 text-sm text-muted-foreground">
              You will be taken to Razorpay to authorise the mandate
              (UPI AutoPay or card). The subscription becomes active only
              after Razorpay confirms the first payment.
            </p>
          </div>
        ) : null}

        {checkoutUrl ? (
          <p className="text-sm">
            Checkout ready:{" "}
            <a
              href={checkoutUrl}
              target="_blank"
              rel="noreferrer"
              className="font-medium text-primary underline"
            >
              Open the Razorpay checkout
            </a>
          </p>
        ) : null}

        <FormError>{subscribeError}</FormError>

        <div>
          <h3 className="text-sm font-medium">Payment history</h3>
          {billing.events.length === 0 ? (
            <p className="mt-1 text-sm text-muted-foreground">
              No payments recorded yet.
            </p>
          ) : (
            <ul className="mt-2 space-y-2">
              {billing.events.map((event) => (
                <li
                  key={event.id}
                  className="flex items-center justify-between gap-2 text-sm"
                >
                  <span>{eventLabel(event.event_type)}</span>
                  <span className="text-muted-foreground">
                    {formatDate(event.created_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <p className="text-sm">
          <Link href="/dashboard" className="text-primary underline">
            Back to overview
          </Link>
        </p>
      </CardContent>
    </Card>
  );
}
