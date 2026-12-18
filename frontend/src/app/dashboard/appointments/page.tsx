"use client";

import * as React from "react";
import { Plus } from "lucide-react";
import { api } from "@/lib/api";
import type { Appointment, ClinicSettings } from "@/lib/types";
import { AppointmentsTable } from "@/components/appointments-table";
import { BookingForm } from "@/components/booking-form";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { FormError, Select } from "@/components/ui/form";
import { ErrorState, LoadingState } from "@/components/ui/states";

export default function AppointmentsPage() {
  const [settings, setSettings] = React.useState<ClinicSettings | null>(null);
  const [appointments, setAppointments] = React.useState<Appointment[]>([]);
  const [status, setStatus] = React.useState("");
  const [doctor, setDoctor] = React.useState("");
  const [bookingOpen, setBookingOpen] = React.useState(false);
  const [error, setError] = React.useState("");
  const [loading, setLoading] = React.useState(true);

  const reload = React.useCallback(() => {
    setLoading(true);
    setError("");
    Promise.all([
      api.getSettings(),
      api.listAppointments({
        status: status || undefined,
        doctor: doctor || undefined,
      }),
    ])
      .then(([s, a]) => {
        setSettings(s);
        setAppointments(a);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, [status, doctor]);

  React.useEffect(() => {
    reload();
  }, [reload]);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Appointments</h1>
          <p className="text-muted-foreground">
            Bookings for your clinic — by phone or from this page.
          </p>
        </div>
        <Button onClick={() => setBookingOpen(true)} disabled={!settings}>
          <Plus />
          Book appointment
        </Button>
      </div>

      <div className="flex flex-wrap gap-3">
        <Select
          aria-label="Filter by status"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
          className="w-auto"
        >
          <option value="">All statuses</option>
          <option value="booked">Booked</option>
          <option value="cancelled">Cancelled</option>
        </Select>
        <Select
          aria-label="Filter by doctor"
          value={doctor}
          onChange={(e) => setDoctor(e.target.value)}
          className="w-auto"
        >
          <option value="">All doctors</option>
          {(settings?.doctors ?? []).map((d) => (
            <option key={d.name} value={d.name}>
              {d.name}
            </option>
          ))}
        </Select>
      </div>

      {settings ? <FormError>{error}</FormError> : null}
      {loading ? (
        <LoadingState label="Loading appointments…" />
      ) : !settings ? (
        <ErrorState
          title="Could not load appointments"
          description={error || "Something went wrong while loading."}
          onRetry={reload}
        />
      ) : (
        <AppointmentsTable
          appointments={appointments}
          settings={settings}
          onChanged={reload}
        />
      )}

      <Dialog
        open={bookingOpen}
        onClose={() => setBookingOpen(false)}
        title="Book an appointment"
        description="The same checks apply as on the phone: doctor, hours and working days for your clinic."
      >
        {settings ? (
          <BookingForm
            settings={settings}
            onBooked={() => {
              setBookingOpen(false);
              reload();
            }}
            onCancel={() => setBookingOpen(false)}
          />
        ) : null}
      </Dialog>
    </div>
  );
}
