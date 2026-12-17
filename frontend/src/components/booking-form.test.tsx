import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BookingForm } from "./booking-form";
import type { ClinicSettings } from "@/lib/types";

const SETTINGS: ClinicSettings = {
  clinic_id: 1,
  name: "Sunrise Family Clinic",
  phone: "+91 98765 43210",
  address: "12 MG Road",
  hours: "Monday to Saturday, 9:00 AM to 7:00 PM.",
  consultation_fee: "Rs. 500",
  doctors: [
    { name: "Dr. Ananya Rao", specialty: "General Physician" },
    { name: "Dr. Vikram Shah", specialty: "Pediatrician" },
  ],
  services: ["General consultation"],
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

function nextMonday(): string {
  const d = new Date();
  d.setDate(d.getDate() + (((8 - d.getDay()) % 7) || 7));
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${month}-${day}`;
}

function renderForm() {
  const onBooked = vi.fn();
  const onCancel = vi.fn();
  render(
    <BookingForm settings={SETTINGS} onBooked={onBooked} onCancel={onCancel} />,
  );
  return { onBooked, onCancel };
}

describe("BookingForm", () => {
  it("blocks a booking outside clinic hours before any network call", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    renderForm();
    await user.type(screen.getByLabelText("Patient name"), "Riya Sharma");
    await user.type(screen.getByLabelText("Phone"), "9876543210");
    await user.type(screen.getByLabelText("Date"), nextMonday());
    await user.type(screen.getByLabelText("Time"), "07:00");
    await user.click(screen.getByRole("button", { name: "Book appointment" }));
    expect(
      await screen.findByText(
        "That time is outside clinic hours (09:00–19:00).",
      ),
    ).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it("books a valid slot and calls onBooked", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ id: 1, status: "booked" }), {
          status: 200,
        }),
      ),
    );
    const { onBooked } = renderForm();
    await user.type(screen.getByLabelText("Patient name"), "Riya Sharma");
    await user.type(screen.getByLabelText("Phone"), "9876543210");
    await user.type(screen.getByLabelText("Date"), nextMonday());
    await user.type(screen.getByLabelText("Time"), "10:30");
    await user.click(screen.getByRole("button", { name: "Book appointment" }));
    expect(onBooked).toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it("shows the backend error when the server rejects the booking", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({ detail: "Dr. Ananya Rao already has an appointment overlapping." }),
          { status: 409 },
        ),
      ),
    );
    renderForm();
    await user.type(screen.getByLabelText("Patient name"), "Riya Sharma");
    await user.type(screen.getByLabelText("Phone"), "9876543210");
    await user.type(screen.getByLabelText("Date"), nextMonday());
    await user.type(screen.getByLabelText("Time"), "10:30");
    await user.click(screen.getByRole("button", { name: "Book appointment" }));
    expect(
      await screen.findByText(/already has an appointment/),
    ).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});
