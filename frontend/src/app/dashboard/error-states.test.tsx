import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import OverviewPage from "./page";
import AppointmentsPage from "./appointments/page";
import CallsPage from "./calls/page";
import AuditPage from "./audit/page";
import UsersPage from "./users/page";
import BillingPage from "./billing/page";
import SettingsPage from "./settings/page";

const mocks = vi.hoisted(() => ({
  me: vi.fn(),
  getSettings: vi.fn(),
  listAppointments: vi.fn(),
  listCalls: vi.fn(),
  listAudit: vi.fn(),
  listUsers: vi.fn(),
  getBilling: vi.fn(),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const orig = await importOriginal<typeof import("@/lib/api")>();
  return { ...orig, api: { ...orig.api, ...mocks } };
});

beforeEach(() => {
  vi.clearAllMocks();
  for (const fn of Object.values(mocks)) {
    fn.mockRejectedValue(new Error("Server unreachable"));
  }
});

/** A failed fetch must read as an error with a retry — never as an
 * empty list ("No calls yet") or an endless spinner. */
describe.each([
  ["Overview", () => render(<OverviewPage />), /could not load/i],
  ["Appointments", () => render(<AppointmentsPage />), /could not load/i],
  ["Calls", () => render(<CallsPage />), /could not load/i],
  ["Audit", () => render(<AuditPage />), /could not load/i],
  ["Users", () => render(<UsersPage />), /could not load/i],
  ["Billing", () => render(<BillingPage />), /could not load/i],
  ["Settings", () => render(<SettingsPage />), /could not load/i],
])("%s page on fetch failure", (_name, renderPage, titlePattern) => {
  it("shows an alert with retry and keeps its h1", async () => {
    renderPage();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Server unreachable");
    expect(
      screen.getByRole("heading", { level: 1 }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: titlePattern }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /try again/i }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/no calls logged yet/i)).toBeNull();
    expect(screen.queryByText(/no users found/i)).toBeNull();
    expect(screen.queryByText(/no audit entries yet/i)).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("retry", () => {
  it("re-fetches and renders data after a transient failure", async () => {
    mocks.listCalls
      .mockRejectedValueOnce(new Error("Server unreachable"))
      .mockResolvedValue([]);
    mocks.getSettings.mockResolvedValue({ timezone: "Asia/Kolkata" });
    render(<CallsPage />);
    await userEvent.click(
      await screen.findByRole("button", { name: /try again/i }),
    );
    expect(
      await screen.findByRole("heading", { name: /no calls logged yet/i }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
