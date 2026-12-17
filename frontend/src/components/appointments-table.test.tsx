import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AppointmentsTable } from "./appointments-table";
import type { Appointment, ClinicSettings } from "@/lib/types";

const SETTINGS: ClinicSettings = {
  clinic_id: 1,
  name: "Sunrise Family Clinic",
  phone: "+91 98765 43210",
  address: "12 MG Road",
  hours: "Monday to Saturday, 9:00 AM to 7:00 PM.",
  consultation_fee: "Rs. 500",
  doctors: [{ name: "Dr. Ananya Rao", specialty: "General Physician" }],
  services: [],
  slot_minutes: 30,
  work_start: "09:00",
  work_end: "19:00",
  working_days: [0, 1, 2, 3, 4, 5],
  timezone: "Asia/Kolkata",
  plivo_number: null,
  subscription_active: false,
  subscription_status: "not_configured",
  subscription_id: null,
  current_period_end: null,
  grace_until: null,
  past_due_since: null,
};

const APPTS: Appointment[] = [
  {
    id: 1,
    patient_name: "Riya Sharma",
    phone: "9876543210",
    doctor: "Dr. Ananya Rao",
    reason: "Fever",
    start: "2026-11-16T10:30:00+05:30",
    end: "2026-11-16T11:00:00+05:30",
    status: "booked",
  },
  {
    id: 2,
    patient_name: "Arjun Mehta",
    phone: "9876500001",
    doctor: "Dr. Ananya Rao",
    reason: "",
    start: "2026-11-16T11:00:00+05:30",
    end: "2026-11-16T11:30:00+05:30",
    status: "cancelled",
  },
];

describe("AppointmentsTable", () => {
  it("renders rows with status badges and masks phone numbers", () => {
    render(
      <AppointmentsTable
        appointments={APPTS}
        settings={SETTINGS}
        onChanged={vi.fn()}
      />,
    );
    expect(screen.getByText("Riya Sharma")).toBeInTheDocument();
    expect(screen.getByText("booked")).toBeInTheDocument();
    expect(screen.getByText("cancelled")).toBeInTheDocument();
    expect(screen.getByText("******3210")).toBeInTheDocument();
    // Only the booked row gets action buttons.
    expect(screen.getAllByRole("button", { name: "Cancel" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Reschedule" })).toHaveLength(1);
  });

  it("shows an empty state when there are no appointments", () => {
    render(
      <AppointmentsTable
        appointments={[]}
        settings={SETTINGS}
        onChanged={vi.fn()}
      />,
    );
    expect(screen.getByText("No appointments match")).toBeInTheDocument();
  });

  it("cancels through the API and refreshes", async () => {
    const user = userEvent.setup();
    const onChanged = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ ...APPTS[0], status: "cancelled" }), {
          status: 200,
        }),
      ),
    );
    render(
      <AppointmentsTable
        appointments={APPTS}
        settings={SETTINGS}
        onChanged={onChanged}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(
      await screen.findByRole("button", { name: "Cancel appointment" }),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Cancel appointment" }),
    );
    expect(onChanged).toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});
