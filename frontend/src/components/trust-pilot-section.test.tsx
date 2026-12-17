import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { TrustPilotSection } from "./trust-pilot-section";
import LandingPage from "@/app/page";

describe("TrustPilotSection", () => {
  it("shows the missed-call math as an illustrative example, not a promise", () => {
    render(<TrustPilotSection />);
    expect(screen.getByText(/missed-call math/i)).toBeInTheDocument();
    // 5/day × 26 days = 130; 30% → 39 bookings; 39 × ₹800 = ₹31,200.
    expect(screen.getByText(/130/)).toBeInTheDocument();
    expect(screen.getByText(/39/)).toBeInTheDocument();
    expect(screen.getByText(/₹31,200/)).toBeInTheDocument();
    expect(screen.getAllByText(/illustrative|example/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/not a (guarantee|promise)/i)).toBeInTheDocument();
  });

  it("covers safety boundaries without fake proof", () => {
    const { container } = render(<TrustPilotSection />);
    const text = container.textContent ?? "";
    expect(text).toMatch(/emergency/i);
    expect(text).toMatch(/medical advice/i);
    expect(text).toMatch(/human handoff/i);
    expect(text).toMatch(/double-book/i);
    expect(text).toMatch(/audit/i);
    expect(text).toMatch(/privacy|PII/i);
    expect(text).toMatch(/redact/i);
    expect(text).toMatch(/14-day pilot/i);
    expect(text).toMatch(/pass bar/i);
    expect(text).toMatch(/demo-first/i);
    expect(text).toMatch(/Plivo approval/i);
    expect(text).toMatch(/no live number/i);
    // No invented social proof (the copy explicitly disclaims it).
    expect(text).toMatch(/no testimonials/i);
    expect(text).not.toMatch(/trusted by \d|clinics love|5-star|★★★★★/i);
  });

  it("is included on the landing page", () => {
    render(<LandingPage />);
    expect(screen.getByText(/missed-call math/i)).toBeInTheDocument();
    expect(screen.getByText(/14-day pilot/i)).toBeInTheDocument();
  });
});
