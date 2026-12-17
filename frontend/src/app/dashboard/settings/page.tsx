"use client";

import * as React from "react";
import { api } from "@/lib/api";
import type { ClinicSettings, Me } from "@/lib/types";
import { SettingsForm } from "@/components/settings-form";
import { Card, CardContent } from "@/components/ui/card";
import { FormError } from "@/components/ui/form";
import { LoadingState } from "@/components/ui/states";

export default function SettingsPage() {
  const [settings, setSettings] = React.useState<ClinicSettings | null>(null);
  const [me, setMe] = React.useState<Me | null>(null);
  const [error, setError] = React.useState("");
  const [loading, setLoading] = React.useState(true);

  React.useEffect(() => {
    Promise.all([api.getSettings(), api.me()])
      .then(([s, m]) => {
        setSettings(s);
        setMe(m);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Clinic settings</h1>
        <p className="text-muted-foreground">
          Doctors, hours, fees and timezone — this is what the receptionist
          tells patients and what bookings are checked against.
        </p>
      </div>
      <FormError>{error}</FormError>
      {loading || !settings || !me ? (
        <LoadingState label="Loading settings…" />
      ) : (
        <Card>
          <CardContent className="pt-6">
            <SettingsForm
              initial={settings}
              canEdit={me.role === "owner"}
              onSaved={setSettings}
            />
          </CardContent>
        </Card>
      )}
    </div>
  );
}
