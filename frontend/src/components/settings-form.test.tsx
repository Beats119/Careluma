import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SettingsForm } from "./settings-form";
import type { ClinicSettings } from "@/lib/types";

const SETTINGS: ClinicSettings = {
  clinic_id: 1,
  name: "Sunrise Family Clinic",
  phone: "+91 98765 43210",
  address: "12 MG Road",
  hours: "Monday to Saturday, 9:00 AM to 7:00 PM.",
  consultation_fee: "Rs. 500",
  doctors: [{ name: "Dr. Ananya Rao", specialty: "General Physician" }],
  services: ["General consultation"],
  slot_minutes: 30,
  work_start: "09:00",
  work_end: "19:00",
  working_days: [0, 1, 2, 3, 4, 5],
  timezone: "Asia/Kolkata",
  plivo_number: "+919876543210",
  subscription_active: false,
  subscription_status: "not_configured",
  subscription_id: null,
  current_period_end: null,
  grace_until: null,
  past_due_since: null,
};

describe("SettingsForm", () => {
  it("is read-only for non-owners and has no save button", () => {
    render(
      <SettingsForm initial={SETTINGS} canEdit={false} onSaved={vi.fn()} />,
    );
    expect(screen.getByLabelText("Clinic name")).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: "Save settings" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(/only the owner can change them/),
    ).toBeInTheDocument();
  });

  it("saves an owner edit through the API and reports success", async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({ ...SETTINGS, work_end: "20:00" }),
          { status: 200 },
        ),
      ),
    );
    render(
      <SettingsForm initial={SETTINGS} canEdit onSaved={onSaved} />,
    );
    const closes = screen.getByLabelText("Closes");
    await user.clear(closes);
    await user.type(closes, "20:00");
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    expect(
      await screen.findByText(/Settings saved/),
    ).toBeInTheDocument();
    expect(onSaved).toHaveBeenCalledWith(
      expect.objectContaining({ work_end: "20:00" }),
    );
    vi.unstubAllGlobals();
  });

  it("shows the backend error when a save is rejected", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            detail: "clinic.work_end '08:00' must be after clinic.work_start '09:00'.",
          }),
          { status: 422 },
        ),
      ),
    );
    render(
      <SettingsForm initial={SETTINGS} canEdit onSaved={vi.fn()} />,
    );
    const closes = screen.getByLabelText("Closes");
    await user.clear(closes);
    await user.type(closes, "08:00");
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    expect(
      await screen.findByText(/must be after/),
    ).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("can add and remove doctors", async () => {
    const user = userEvent.setup();
    render(
      <SettingsForm initial={SETTINGS} canEdit onSaved={vi.fn()} />,
    );
    await user.click(screen.getByRole("button", { name: "Add doctor" }));
    expect(screen.getAllByLabelText(/Doctor \d+ name/)).toHaveLength(2);
    await user.click(
      screen.getByRole("button", { name: "Remove doctor Dr. Ananya Rao" }),
    );
    expect(screen.getAllByLabelText(/Doctor \d+ name/)).toHaveLength(1);
  });
});
