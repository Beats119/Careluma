"use client";

import * as React from "react";
import { api, formatWhen, maskPhone } from "@/lib/api";
import type { Appointment, ClinicSettings } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { FormError, Input, Label } from "@/components/ui/form";
import { EmptyState } from "@/components/ui/states";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

/** Appointments table with reschedule / cancel. The page owns the
 * data; this component owns the two dialogs and the calls that
 * drive them. */
export function AppointmentsTable({
  appointments,
  settings,
  onChanged,
}: {
  appointments: Appointment[];
  settings: ClinicSettings;
  onChanged: () => void;
}) {
  const [rescheduling, setRescheduling] =
    React.useState<Appointment | null>(null);
  const [cancelling, setCancelling] = React.useState<Appointment | null>(null);
  const [newDate, setNewDate] = React.useState("");
  const [newTime, setNewTime] = React.useState("");
  const [error, setError] = React.useState("");
  const [busy, setBusy] = React.useState(false);

  async function doReschedule() {
    if (!rescheduling || !newDate || !newTime) return;
    setBusy(true);
    setError("");
    try {
      await api.rescheduleAppointment(
        rescheduling.id,
        `${newDate}T${newTime}:00`,
      );
      setRescheduling(null);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reschedule failed.");
    } finally {
      setBusy(false);
    }
  }

  async function doCancel() {
    if (!cancelling) return;
    setBusy(true);
    setError("");
    try {
      await api.cancelAppointment(cancelling.id);
      setCancelling(null);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cancel failed.");
    } finally {
      setBusy(false);
    }
  }

  if (appointments.length === 0) {
    return (
      <EmptyState
        title="No appointments match"
        description="Try a different filter, or book the first appointment."
      />
    );
  }

  return (
    <>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>When</TableHead>
            <TableHead>Patient</TableHead>
            <TableHead>Doctor</TableHead>
            <TableHead>Reason</TableHead>
            <TableHead>Phone</TableHead>
            <TableHead>Status</TableHead>
            <TableHead><span className="sr-only">Actions</span></TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {appointments.map((a) => (
            <TableRow key={a.id}>
              <TableCell className="whitespace-nowrap">
                {formatWhen(a.start, settings.timezone)}
              </TableCell>
              <TableCell className="font-medium">{a.patient_name}</TableCell>
              <TableCell>{a.doctor}</TableCell>
              <TableCell>{a.reason || "—"}</TableCell>
              <TableCell>{maskPhone(a.phone)}</TableCell>
              <TableCell>
                <Badge
                  variant={a.status === "booked" ? "success" : "destructive"}
                >
                  {a.status}
                </Badge>
              </TableCell>
              <TableCell className="whitespace-nowrap text-right">
                {a.status === "booked" ? (
                  <span className="flex justify-end gap-1">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => {
                        setRescheduling(a);
                        setNewDate(a.start.slice(0, 10));
                        setNewTime(a.start.slice(11, 16));
                        setError("");
                      }}
                    >
                      Reschedule
                    </Button>
                    <Button
                      variant="destructive"
                      size="sm"
                      onClick={() => {
                        setCancelling(a);
                        setError("");
                      }}
                    >
                      Cancel
                    </Button>
                  </span>
                ) : null}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>

      <Dialog
        open={rescheduling !== null}
        onClose={() => setRescheduling(null)}
        title="Reschedule appointment"
        description={
          rescheduling
            ? `${rescheduling.patient_name} with ${rescheduling.doctor}`
            : undefined
        }
      >
        <div className="flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-2">
              <Label htmlFor="rs-date">New date</Label>
              <Input
                id="rs-date"
                type="date"
                value={newDate}
                onChange={(e) => setNewDate(e.target.value)}
                disabled={busy}
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="rs-time">New time</Label>
              <Input
                id="rs-time"
                type="time"
                value={newTime}
                onChange={(e) => setNewTime(e.target.value)}
                disabled={busy}
              />
            </div>
          </div>
          <FormError>{error}</FormError>
          <div className="flex justify-end gap-2">
            <Button
              variant="outline"
              onClick={() => setRescheduling(null)}
              disabled={busy}
            >
              Keep as is
            </Button>
            <Button onClick={doReschedule} disabled={busy || !newDate || !newTime}>
              {busy ? "Moving…" : "Move appointment"}
            </Button>
          </div>
        </div>
      </Dialog>

      <Dialog
        open={cancelling !== null}
        onClose={() => setCancelling(null)}
        title="Cancel appointment"
        description={
          cancelling
            ? `${cancelling.patient_name} with ${cancelling.doctor} — ${formatWhen(cancelling.start, settings.timezone)}`
            : undefined
        }
      >
        <div className="flex flex-col gap-4">
          <p className="text-sm text-muted-foreground">
            The patient is not notified automatically — please call or
            message them directly about the cancellation.
          </p>
          <FormError>{error}</FormError>
          <div className="flex justify-end gap-2">
            <Button
              variant="outline"
              onClick={() => setCancelling(null)}
              disabled={busy}
            >
              Keep it
            </Button>
            <Button
              variant="destructive"
              onClick={doCancel}
              disabled={busy}
            >
              {busy ? "Cancelling…" : "Cancel appointment"}
            </Button>
          </div>
        </div>
      </Dialog>
    </>
  );
}
