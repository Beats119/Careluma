"use client";

import * as React from "react";
import Link from "next/link";
import { Stethoscope } from "lucide-react";
import { Button } from "@/components/ui/button";
import { BRAND_NAME } from "@/lib/brand";

/** App-level error boundary: a render/runtime failure shows a
 * branded, recoverable page instead of a blank screen. */
export default function GlobalError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-4 bg-background px-4 text-center">
      <span className="flex size-11 items-center justify-center rounded-lg bg-primary text-primary-foreground">
        <Stethoscope className="size-6" aria-hidden="true" />
      </span>
      <p className="text-sm font-medium text-muted-foreground">{BRAND_NAME}</p>
      <h1 className="text-3xl font-bold tracking-tight">
        Something went wrong
      </h1>
      <p role="alert" className="max-w-md text-muted-foreground">
        This page hit an unexpected error. Your clinic&apos;s bookings and
        call logs are not affected — try again, and contact support if it
        keeps happening.
      </p>
      <div className="flex flex-wrap justify-center gap-3">
        <Button onClick={reset}>Try again</Button>
        <Button asChild variant="outline">
          <Link href="/dashboard">Go to your dashboard</Link>
        </Button>
      </div>
    </main>
  );
}
