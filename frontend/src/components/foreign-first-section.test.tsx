import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { ForeignFirstSection } from "./foreign-first-section";
import LandingPage from "@/app/page";

describe("ForeignFirstSection", () => {
  it("speaks to US/UK practices and after-hours capture", () => {
    const { container } = render(<ForeignFirstSection />);
    const text = container.textContent ?? "";
    expect(text).toMatch(/US (and|&) UK|United States/i);
    expect(text).toMatch(/after-hours/i);
    expect(text).toMatch(/weekend/i);
    expect(text).toMatch(/Canada|Australia|UAE/i);
  });

  it("shows $/£ ROI math labelled illustrative, not a promise", () => {
    const { container } = render(<ForeignFirstSection />);
    const text = container.textContent ?? "";
    expect(text).toMatch(/illustrative/i);
    expect(text).toMatch(/not a (guarantee|promise)/i);
    // US: 5/day x 22 days = 110; 30% = 33 bookings; 33 x $350 = $11,550.
    expect(text).toMatch(/\$11,550/);
    expect(text).toMatch(/£6,600|£6,203/);
  });

  it("labels every foreign price proposed / pending approval", () => {
    const { container } = render(<ForeignFirstSection />);
    const text = container.textContent ?? "";
    expect(text).toMatch(/\$1,500/);
    expect(text).toMatch(/\$497/);
    expect(text).toMatch(/£1,200/);
    expect(text).toMatch(/£397/);
    expect(text).toMatch(/CAD ?2,000/);
    expect(text).toMatch(/AUD ?2,300/);
    expect(text).toMatch(/AED ?5,500/);
    expect(screen.getAllByText(/proposed.*pending approval/i).length).toBeGreaterThan(0);
    expect(text).toMatch(/not yet a confirmed offer|pending approval/i);
    // India stays the approved offer.
    expect(text).toMatch(/₹15,000/);
    expect(text).toMatch(/approved/i);
  });

  it("is honest on compliance: demo has no PHI, live needs BAA/DPA + telecom checks", () => {
    const { container } = render(<ForeignFirstSection />);
    const text = container.textContent ?? "";
    expect(text).toMatch(/demo/i);
    expect(text).toMatch(/no (PHI|real patient)/i);
    expect(text).toMatch(/BAA/);
    expect(text).toMatch(/DPA/);
    expect(text).toMatch(/telecom|phone-number|number checks/i);
    expect(text).not.toMatch(/HIPAA[- ]compliant|HIPAA[- ]certified|GDPR[- ]compliant/i);
  });

  it("invents no testimonials, logos or social proof", () => {
    const { container } = render(<ForeignFirstSection />);
    const text = container.textContent ?? "";
    expect(text).not.toMatch(
      /trusted by \d|clinics love|5-star|★★★★★|testimonial from/i,
    );
  });

  it("is on the landing page while the India trust/pilot section stays", () => {
    render(<LandingPage />);
    expect(screen.getAllByText(/after-hours/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/missed-call math/i)).toBeInTheDocument();
    expect(screen.getByText(/14-day pilot/i)).toBeInTheDocument();
  });
});
