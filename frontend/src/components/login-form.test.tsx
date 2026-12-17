import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LoginForm } from "./login-form";

describe("LoginForm", () => {
  it("shows a client-side error when fields are empty", async () => {
    const user = userEvent.setup();
    render(<LoginForm />);
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(
      await screen.findByText("Enter your email and password."),
    ).toBeInTheDocument();
  });

  it("calls onSuccess on a good login", async () => {
    const user = userEvent.setup();
    const onSuccess = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ role: "owner", clinic_id: 1 }), {
          status: 200,
        }),
      ),
    );
    render(<LoginForm onSuccess={onSuccess} />);
    await user.type(screen.getByLabelText("Email"), "owner@clinic.in");
    await user.type(screen.getByLabelText("Password"), "Secret123!");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(onSuccess).toHaveBeenCalledWith("owner");
    vi.unstubAllGlobals();
  });

  it("shows the server's message on a bad login", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ detail: "invalid email or password." }), {
          status: 401,
        }),
      ),
    );
    render(<LoginForm />);
    await user.type(screen.getByLabelText("Email"), "owner@clinic.in");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(
      await screen.findByText("invalid email or password."),
    ).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});
