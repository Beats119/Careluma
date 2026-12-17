"use client";

import * as React from "react";
import { api } from "@/lib/api";
import type { ClinicSettings } from "@/lib/types";
import {
  bookingStartIso,
  cleanPhone,
  validateBooking,
  type BookingInput,
} from "@/lib/validation";
import { Button } from "@/components/ui/button";
import {
  FieldError,
  FormError,
  Input,
  Label,
  Select,
  Textarea,
} from "@/components/ui/form";

/** Book-appointment form. Validates like the backend (same rules,
 * same messages) before sending, and surfaces the backend's own
 * error — e.g. a double-booking — when the server rejects it. */
export function BookingForm({
  settings,
  onBooked,
  onCancel,
}: {
  settings: ClinicSettings;
  onBooked: () => void;
  onCancel: () => void;
}) {
  const [input, setInput] = React.useState<BookingInput>({
    patient_name: "",
    phone: "",
    doctor: settings.doctors[0]?.name ?? "",
    reason: "",
    date: "",
    time: "",
  });
  const [errors, setErrors] = React.useState<string[]>([]);
  const [serverError, setServerError] = React.useState("");
  const [busy, setBusy] = React.useState(false);

  function set<K extends keyof BookingInput>(key: K, value: BookingInput[K]) {
    setInput((prev) => ({ ...prev, [key]: value }));
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setServerError("");
    const problems = validateBooking(input, {
      work_start: settings.work_start,
      work_end: settings.work_end,
      working_days: settings.working_days,
      slot_minutes: settings.slot_minutes,
      doctors: settings.doctors,
    });
    setErrors(problems);
    if (problems.length > 0) return;
    setBusy(true);
    try {
      await api.bookAppointment({
        patient_name: input.patient_name.trim(),
        phone: cleanPhone(input.phone),
        doctor: input.doctor,
        reason: input.reason.trim(),
        start: bookingStartIso(input),
      });
      onBooked();
    } catch (err) {
      setServerError(
        err instanceof Error ? err.message : "Booking failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <Label htmlFor="bf-name">Patient name</Label>
        <Input
          id="bf-name"
          value={input.patient_name}
          onChange={(e) => set("patient_name", e.target.value)}
          placeholder="Riya Sharma"
          disabled={busy}
        />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="bf-phone">Phone</Label>
        <Input
          id="bf-phone"
          inputMode="tel"
          value={input.phone}
          onChange={(e) => set("phone", e.target.value)}
          placeholder="98765 43210"
          disabled={busy}
        />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="bf-doctor">Doctor</Label>
        <Select
          id="bf-doctor"
          value={input.doctor}
          onChange={(e) => set("doctor", e.target.value)}
          disabled={busy}
        >
          {settings.doctors.map((d) => (
            <option key={d.name} value={d.name}>
              {d.name} — {d.specialty}
            </option>
          ))}
        </Select>
      </div>
      <div className="grid grid-cols-2 gap-4">
        <div className="flex flex-col gap-2">
          <Label htmlFor="bf-date">Date</Label>
          <Input
            id="bf-date"
            type="date"
            value={input.date}
            onChange={(e) => set("date", e.target.value)}
            disabled={busy}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="bf-time">Time</Label>
          <Input
            id="bf-time"
            type="time"
            value={input.time}
            onChange={(e) => set("time", e.target.value)}
            disabled={busy}
          />
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        Clinic hours {settings.work_start}–{settings.work_end} ·{" "}
        {settings.slot_minutes}-minute slots · times are clinic-local (
        {settings.timezone}).
      </p>
      <div className="flex flex-col gap-2">
        <Label htmlFor="bf-reason">Reason (optional)</Label>
        <Textarea
          id="bf-reason"
          value={input.reason}
          onChange={(e) => set("reason", e.target.value)}
          placeholder="Fever, follow-up…"
          disabled={busy}
        />
      </div>
      {errors.map((err) => (
        <FieldError key={err}>{err}</FieldError>
      ))}
      <FormError>{serverError}</FormError>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy}>
          {busy ? "Booking…" : "Book appointment"}
        </Button>
      </div>
    </form>
  );
}
