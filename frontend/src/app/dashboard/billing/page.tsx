"use client";

import * as React from "react";
import { ApiError, api } from "@/lib/api";
import type { BillingInfo, Me } from "@/lib/types";
import { BillingCard } from "@/components/billing-card";
import { FormError } from "@/components/ui/form";
import { ErrorState, LoadingState } from "@/components/ui/states";

/** Billing section (owner only): plan, status, next billing date,
 * payment history from stored webhook events, subscribe action. */
export default function BillingPage() {
  const [me, setMe] = React.useState<Me | null>(null);
  const [billing, setBilling] = React.useState<BillingInfo | null>(null);
  const [error, setError] = React.useState("");
  const [loading, setLoading] = React.useState(true);
  const [subscribing, setSubscribing] = React.useState(false);
  const [subscribeError, setSubscribeError] = React.useState("");
  const [checkoutUrl, setCheckoutUrl] = React.useState<string | null>(null);

  const load = React.useCallback(() => {
    setLoading(true);
    setError("");
    Promise.all([api.me(), api.getBilling()])
      .then(([m, b]) => {
        setMe(m);
        setBilling(b);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  async function subscribe() {
    setSubscribing(true);
    setSubscribeError("");
    setCheckoutUrl(null);
    try {
      const result = await api.subscribe();
      if (result.short_url) {
        setCheckoutUrl(result.short_url);
        window.open(result.short_url, "_blank", "noopener");
      } else {
        setSubscribeError(
          "Razorpay created the subscription but returned no checkout link — please contact support.",
        );
      }
      setBilling(await api.getBilling());
    } catch (e) {
      setSubscribeError(
        e instanceof ApiError
          ? e.message
          : "Could not start the checkout — please try again later.",
      );
    } finally {
      setSubscribing(false);
    }
  }

  if (loading || !billing || (me && me.role !== "owner")) {
    return (
      <div className="flex flex-col gap-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Billing</h1>
          <p className="text-muted-foreground">
            Subscription and payment history for this clinic.
          </p>
        </div>
        {loading ? (
          <LoadingState label="Loading billing…" />
        ) : !billing ? (
          <ErrorState
            title="Could not load billing"
            description={error || "Something went wrong while loading."}
            onRetry={load}
          />
        ) : (
          <FormError>
            Only the clinic owner can view billing. Ask the owner to open
            this page.
          </FormError>
        )}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Billing</h1>
        <p className="text-muted-foreground">
          Subscription and payment history for this clinic.
        </p>
      </div>
      <FormError>{error}</FormError>
      <BillingCard
        billing={billing}
        onSubscribe={subscribe}
        subscribing={subscribing}
        subscribeError={subscribeError}
        checkoutUrl={checkoutUrl}
      />
    </div>
  );
}
