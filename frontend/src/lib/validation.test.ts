import { describe, expect, it } from "vitest";
import { validateBooking, type ClinicRules } from "./validation";

const RULES: ClinicRules = {
  work_start: "09:00",
  work_end: "19:00",
  working_days: [0, 1, 2, 3, 4, 5],
  slot_minutes: 30,
  doctors: [{ name: "Dr. Ananya Rao" }, { name: "Dr. Vikram Shah" }],
};

function input(overrides: Record<string, string> = {}) {
  return {
    patient_name: "Riya Sharma",
    phone: "9876543210",
    doctor: "Dr. Ananya Rao",
    reason: "Fever",
    date: "2026-11-16", // a Monday
    time: "10:30",
    ...overrides,
  };
}

describe("validateBooking", () => {
  const now = new Date("2026-11-14T09:00:00");

  it("accepts a valid booking", () => {
    expect(validateBooking(input(), RULES, now)).toEqual([]);
  });

  it("rejects an empty name and a short phone", () => {
    const errors = validateBooking(
      input({ patient_name: "  ", phone: "123" }),
      RULES,
      now,
    );
    expect(errors).toContain("Patient name is required.");
    expect(errors).toContain("Phone must be 10–15 digits.");
  });

  it("accepts a phone with spaces, dashes and a leading +", () => {
    expect(
      validateBooking(input({ phone: "+91 98765 43210" }), RULES, now),
    ).toEqual([]);
  });

  it("rejects an unknown doctor", () => {
    const errors = validateBooking(
      input({ doctor: "Dr. Nobody" }),
      RULES,
      now,
    );
    expect(errors.some((e) => e.includes("Unknown doctor"))).toBe(true);
  });

  it("rejects a past time", () => {
    const errors = validateBooking(
      input({ date: "2026-11-13", time: "10:30" }),
      RULES,
      now,
    );
    expect(errors).toContain("That time is in the past.");
  });

  it("rejects a Sunday (closed day)", () => {
    // 2026-11-15 is a Sunday.
    const errors = validateBooking(
      input({ date: "2026-11-15", time: "10:30" }),
      RULES,
      now,
    );
    expect(errors).toContain("The clinic is closed on that day.");
  });

  it("rejects times outside clinic hours, including the closing edge", () => {
    expect(
      validateBooking(input({ time: "07:00" }), RULES, now),
    ).toContain(
      "That time is outside clinic hours (09:00–19:00).",
    );
    // 19:00 + 30 min ends after closing.
    expect(
      validateBooking(input({ time: "19:00" }), RULES, now),
    ).toContain(
      "That time is outside clinic hours (09:00–19:00).",
    );
    // 18:30 + 30 min ends exactly at closing — allowed.
    expect(validateBooking(input({ time: "18:30" }), RULES, now)).toEqual([]);
  });
});
