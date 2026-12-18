import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { metadata } from "./layout";
import LandingPage from "./page";
import LoginPage from "./login/page";
import DashboardLayout from "./dashboard/layout";

// layout.tsx imports globals.css; vitest cannot run the PostCSS pipeline.
vi.mock("./globals.css", () => ({}));

const mocks = vi.hoisted(() => ({ me: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/dashboard/calls",
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const orig = await importOriginal<typeof import("@/lib/api")>();
  return { ...orig, api: { ...orig.api, me: mocks.me } };
});

beforeEach(() => {
  vi.clearAllMocks();
  mocks.me.mockResolvedValue({
    email: "owner@clinic.example",
    role: "owner",
    clinic_id: 1,
  });
});

describe("Careluma branding", () => {
  it("root metadata carries the Careluma name", () => {
    expect(String(metadata.title)).toContain("Careluma");
    expect(String(metadata.description)).toContain("Careluma");
  });

  it("landing page header and footer say Careluma, not the old generic name", () => {
    render(<LandingPage />);
    expect(screen.getAllByText(/Careluma/).length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(/Clinic Voice Receptionist/)).toBeNull();
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  });

  it("login page says Careluma and has exactly one h1", () => {
    render(<LoginPage />);
    expect(screen.getByText(/Careluma/)).toBeInTheDocument();
    expect(screen.queryByText(/Clinic Voice Receptionist/)).toBeNull();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("dashboard shell: Careluma brand, skip link, labelled nav, aria-current", async () => {
    render(
      <DashboardLayout>
        <h1>Call logs</h1>
      </DashboardLayout>,
    );
    expect(await screen.findByText("Careluma")).toBeInTheDocument();
    expect(screen.queryByText("Clinic Receptionist")).toBeNull();
    const skip = screen.getByRole("link", { name: /skip to content/i });
    expect(skip).toHaveAttribute("href", "#main-content");
    expect(document.getElementById("main-content")).not.toBeNull();
    expect(
      screen.getByRole("navigation", { name: /dashboard/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /call logs/i })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(
      screen.getByRole("link", { name: /overview/i }),
    ).not.toHaveAttribute("aria-current");
  });
});
