"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Stethoscope } from "lucide-react";
import { LoginForm } from "@/components/login-form";
import { BRAND_DESCRIPTOR, BRAND_NAME } from "@/lib/brand";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

export default function LoginPage() {
  const router = useRouter();
  return (
    <div className="flex min-h-screen items-center justify-center bg-muted/50 px-4">
      <div className="w-full max-w-md">
        <Link
          href="/"
          className="mb-6 flex items-center justify-center gap-2 font-semibold"
        >
          <span className="flex size-9 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <Stethoscope className="size-5" aria-hidden="true" />
          </span>
          <span>
            {BRAND_NAME}
            <span className="block text-xs font-normal text-muted-foreground">
              {BRAND_DESCRIPTOR}
            </span>
          </span>
        </Link>
        <Card>
          <CardHeader>
            <CardTitle as="h1">Sign in to your clinic</CardTitle>
            <CardDescription>
              Use the email and password your clinic operator gave you.
              Accounts are created by the operator — there is no public
              sign-up.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <LoginForm onSuccess={() => router.push("/dashboard")} />
          </CardContent>
        </Card>
        <p className="mt-4 text-center text-sm text-muted-foreground">
          <Link href="/" className="underline underline-offset-4">
            Back to the home page
          </Link>
        </p>
      </div>
    </div>
  );
}
