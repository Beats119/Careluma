import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BillingCard } from "./billing-card";
import type { BillingInfo } from "@/lib/types";

function billing(overrides: Partial<BillingInfo> = {}): BillingInfo {
  return {
    configured: true,
    billing_enforced: false,
    plan_name: "Clinic Receptionist — Monthly",
    plan_amount_paise: 500_000,
    plan_interval: "monthly",
    setup_fee_paise: 1_500_000,
    currency: "INR",
    status: "not_configured",
    subscription_active: false,
    subscription_id: null,
    current_period_end: null,
    grace_until: null,
    past_due_since: null,
    grace_days: 7,
    events: [],
    ...overrides,
  };
}

describe("BillingCard", () => {
  it("shows an honest not-configured state and no fake checkout", () => {
    render(
      <BillingCard
        billing={billing({ configured: false })}
        onSubscribe={vi.fn()}
        subscribing={false}
        subscribeError=""
        checkoutUrl={null}
      />,
    );
    expect(screen.getByText("Billing not configured")).toBeInTheDocument();
    expect(screen.getByText(/not configured yet/)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Subscribe/ }),
    ).not.toBeInTheDocument();
  });

  it("shows plan, active status, next billing date and history", () => {
    render(
      <BillingCard
        billing={billing({
          status: "active",
          subscription_active: true,
          subscription_id: "sub_123",
          current_period_end: "2026-12-14T00:00:00+00:00",
          events: [
            {
              id: 1,
              event_id: "evt_1",
              event_type: "subscription.activated",
              subscription_id: "sub_123",
              created_at: "2026-11-14T00:00:00+00:00",
            },
            {
              id: 2,
              event_id: "evt_2",
              event_type: "subscription.charged",
              subscription_id: "sub_123",
              created_at: "2026-11-14T00:00:00+00:00",
            },
          ],
        })}
        onSubscribe={vi.fn()}
        subscribing={false}
        subscribeError=""
        checkoutUrl={null}
      />,
    );
    expect(screen.getByText("Active")).toBeInTheDocument();
    expect(screen.getByText(/₹5,000 per month/)).toBeInTheDocument();
    expect(screen.getByText(/₹15,000 one-time/)).toBeInTheDocument();
    expect(screen.getByText(/sub_123/)).toBeInTheDocument();
    expect(screen.getByText("14 Dec 2026")).toBeInTheDocument();
    expect(
      screen.getByText("Subscription activated"),
    ).toBeInTheDocument();
    expect(screen.getByText("Payment charged")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Subscribe/ }),
    ).not.toBeInTheDocument();
  });

  it("explains the past-due grace window", () => {
    render(
      <BillingCard
        billing={billing({
          status: "past_due",
          grace_until: "2026-11-21T00:00:00+00:00",
        })}
        onSubscribe={vi.fn()}
        subscribing={false}
        subscribeError=""
        checkoutUrl={null}
      />,
    );
    expect(screen.getByText("Past due")).toBeInTheDocument();
    expect(screen.getByText(/7-day grace period/)).toBeInTheDocument();
    expect(screen.getByText(/21 Nov 2026/)).toBeInTheDocument();
  });

  it("offers subscribe when configured but unsubscribed, and calls back", async () => {
    const user = userEvent.setup();
    const onSubscribe = vi.fn();
    render(
      <BillingCard
        billing={billing()}
        onSubscribe={onSubscribe}
        subscribing={false}
        subscribeError=""
        checkoutUrl={null}
      />,
    );
    await user.click(
      screen.getByRole("button", { name: /Subscribe — ₹5,000\/month/ }),
    );
    expect(onSubscribe).toHaveBeenCalledOnce();
  });

  it("shows the checkout link and subscribe errors", () => {
    render(
      <BillingCard
        billing={billing({ status: "created" })}
        onSubscribe={vi.fn()}
        subscribing={false}
        subscribeError="Razorpay could not create the subscription."
        checkoutUrl="https://rzp.io/i/fake123"
      />,
    );
    expect(screen.getByText("Awaiting payment")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Open the Razorpay checkout/ }),
    ).toHaveAttribute("href", "https://rzp.io/i/fake123");
    expect(
      screen.getByText(/could not create the subscription/),
    ).toBeInTheDocument();
  });
});
