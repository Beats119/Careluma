"use client";

import * as React from "react";
import { Plus, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import {
  COMMON_TIMEZONES,
  WEEKDAYS,
  type ClinicSettings,
} from "@/lib/types";
import { Button } from "@/components/ui/button";
import {
  FormError,
  FormNote,
  Input,
  Label,
  Select,
  Textarea,
} from "@/components/ui/form";

/** Per-clinic settings form. Owners edit; everyone else sees the
 * same form read-only. Only the fields the backend accepts are
 * sent, and a failed save reports the backend's own message. */
export function SettingsForm({
  initial,
  canEdit,
  onSaved,
}: {
  initial: ClinicSettings;
  canEdit: boolean;
  onSaved: (settings: ClinicSettings) => void;
}) {
  const [form, setForm] = React.useState<ClinicSettings>(initial);
  const [timezoneOther, setTimezoneOther] = React.useState(
    COMMON_TIMEZONES.includes(initial.timezone) ? "" : initial.timezone,
  );
  const [error, setError] = React.useState("");
  const [saved, setSaved] = React.useState(false);
  const [busy, setBusy] = React.useState(false);

  function set<K extends keyof ClinicSettings>(
    key: K,
    value: ClinicSettings[K],
  ) {
    setForm((prev) => ({ ...prev, [key]: value }));
    setSaved(false);
  }

  function toggleDay(day: number) {
    const days = form.working_days.includes(day)
      ? form.working_days.filter((d) => d !== day)
      : [...form.working_days, day].sort();
    set("working_days", days);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setSaved(false);
    if (form.doctors.length === 0) {
      setError("The clinic needs at least one doctor to take bookings.");
      return;
    }
    if (form.working_days.length === 0) {
      setError("Choose at least one working day.");
      return;
    }
    setBusy(true);
    try {
      const savedSettings = await api.updateSettings({
        name: form.name,
        phone: form.phone,
        address: form.address,
        hours: form.hours,
        consultation_fee: form.consultation_fee,
        doctors: form.doctors,
        services: form.services,
        slot_minutes: form.slot_minutes,
        work_start: form.work_start,
        work_end: form.work_end,
        working_days: form.working_days,
        timezone: timezoneOther || form.timezone,
        plivo_number: form.plivo_number,
      });
      onSaved(savedSettings);
      setForm(savedSettings);
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setBusy(false);
    }
  }

  const disabled = !canEdit || busy;
  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      {!canEdit ? (
        <FormNote>
          You can view the clinic settings, but only the owner can change
          them.
        </FormNote>
      ) : null}
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-name">Clinic name</Label>
          <Input
            id="set-name"
            value={form.name}
            onChange={(e) => set("name", e.target.value)}
            disabled={disabled}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-phone">Clinic phone</Label>
          <Input
            id="set-phone"
            value={form.phone}
            onChange={(e) => set("phone", e.target.value)}
            disabled={disabled}
          />
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="set-address">Address</Label>
        <Input
          id="set-address"
          value={form.address}
          onChange={(e) => set("address", e.target.value)}
          disabled={disabled}
        />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-hours">Hours (as patients hear them)</Label>
          <Input
            id="set-hours"
            value={form.hours}
            onChange={(e) => set("hours", e.target.value)}
            disabled={disabled}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-fee">Consultation fee</Label>
          <Input
            id="set-fee"
            value={form.consultation_fee}
            onChange={(e) => set("consultation_fee", e.target.value)}
            disabled={disabled}
          />
        </div>
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-start">Opens</Label>
          <Input
            id="set-start"
            type="time"
            value={form.work_start}
            onChange={(e) => set("work_start", e.target.value)}
            disabled={disabled}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-end">Closes</Label>
          <Input
            id="set-end"
            type="time"
            value={form.work_end}
            onChange={(e) => set("work_end", e.target.value)}
            disabled={disabled}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-slot">Slot length (minutes)</Label>
          <Input
            id="set-slot"
            type="number"
            min={5}
            max={120}
            step={5}
            value={form.slot_minutes}
            onChange={(e) => set("slot_minutes", Number(e.target.value))}
            disabled={disabled}
          />
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <span className="text-sm font-medium">Working days</span>
        <div className="flex flex-wrap gap-2">
          {WEEKDAYS.map((day, i) => (
            <Button
              key={day}
              type="button"
              variant={form.working_days.includes(i) ? "default" : "outline"}
              size="sm"
              onClick={() => toggleDay(i)}
              disabled={disabled}
              aria-pressed={form.working_days.includes(i)}
            >
              {day.slice(0, 3)}
            </Button>
          ))}
        </div>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-tz">Timezone</Label>
          <Select
            id="set-tz"
            value={
              COMMON_TIMEZONES.includes(form.timezone)
                ? form.timezone
                : "other"
            }
            onChange={(e) => {
              if (e.target.value === "other") {
                setTimezoneOther(form.timezone);
              } else {
                set("timezone", e.target.value);
                setTimezoneOther("");
              }
            }}
            disabled={disabled}
          >
            {COMMON_TIMEZONES.map((tz) => (
              <option key={tz} value={tz}>
                {tz}
              </option>
            ))}
            <option value="other">Other…</option>
          </Select>
          {timezoneOther !== "" || !COMMON_TIMEZONES.includes(form.timezone) ? (
            <Input
              aria-label="Other timezone (IANA name)"
              placeholder="e.g. Asia/Kolkata"
              value={timezoneOther || form.timezone}
              onChange={(e) => {
                setTimezoneOther(e.target.value);
                set("timezone", e.target.value);
              }}
              disabled={disabled}
            />
          ) : null}
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="set-plivo">Receptionist phone number</Label>
          <Input
            id="set-plivo"
            value={form.plivo_number ?? ""}
            onChange={(e) => set("plivo_number", e.target.value || null)}
            placeholder="+91 …"
            disabled={disabled}
          />
          <p className="text-xs text-muted-foreground">
            The Indian number patients dial to reach the AI receptionist.
          </p>
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="set-services">Services (one per line)</Label>
        <Textarea
          id="set-services"
          value={form.services.join("\n")}
          onChange={(e) =>
            set(
              "services",
              e.target.value.split("\n").map((s) => s.trim()).filter(Boolean),
            )
          }
          disabled={disabled}
        />
      </div>
      <div className="flex flex-col gap-3">
        <span className="text-sm font-medium">Doctors</span>
        {form.doctors.map((d, i) => (
          <div key={i} className="flex gap-2">
            <Input
              aria-label={`Doctor ${i + 1} name`}
              value={d.name}
              onChange={(e) => {
                const doctors = [...form.doctors];
                doctors[i] = { ...doctors[i], name: e.target.value };
                set("doctors", doctors);
              }}
              placeholder="Dr. Ananya Rao"
              disabled={disabled}
            />
            <Input
              aria-label={`Doctor ${i + 1} specialty`}
              value={d.specialty}
              onChange={(e) => {
                const doctors = [...form.doctors];
                doctors[i] = { ...doctors[i], specialty: e.target.value };
                set("doctors", doctors);
              }}
              placeholder="General Physician"
              disabled={disabled}
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={`Remove doctor ${d.name || i + 1}`}
              disabled={disabled}
              onClick={() =>
                set(
                  "doctors",
                  form.doctors.filter((_, j) => j !== i),
                )
              }
            >
              <Trash2 />
            </Button>
          </div>
        ))}
        <div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled}
            onClick={() =>
              set("doctors", [...form.doctors, { name: "", specialty: "" }])
            }
          >
            <Plus />
            Add doctor
          </Button>
        </div>
      </div>
      <FormError>{error}</FormError>
      {saved ? (
        <FormNote>Settings saved. New bookings use them immediately.</FormNote>
      ) : null}
      {canEdit ? (
        <div>
          <Button type="submit" disabled={busy}>
            {busy ? "Saving…" : "Save settings"}
          </Button>
        </div>
      ) : null}
    </form>
  );
}
