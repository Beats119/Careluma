import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { EmptyState, ErrorState, LoadingState } from "./states";
import { CardTitle } from "./card";
import { Table, TableHead, TableHeader, TableRow } from "./table";
import { Dialog } from "./dialog";

describe("LoadingState", () => {
  it("announces politely and hides the decorative spinner from AT", () => {
    const { container } = render(<LoadingState label="Loading calls…" />);
    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("aria-live", "polite");
    expect(status).toHaveTextContent("Loading calls…");
    expect(container.querySelector("svg")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
  });
});

describe("EmptyState", () => {
  it("exposes its title as a heading", () => {
    render(<EmptyState title="No calls logged yet" description="Later." />);
    expect(
      screen.getByRole("heading", { name: "No calls logged yet" }),
    ).toBeInTheDocument();
  });
});

describe("ErrorState", () => {
  it("is an alert with a heading and a working retry button", async () => {
    const onRetry = vi.fn();
    render(
      <ErrorState
        title="Could not load call logs"
        description="The server is unreachable."
        onRetry={onRetry}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The server is unreachable.",
    );
    expect(
      screen.getByRole("heading", { name: "Could not load call logs" }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("omits the retry button when no handler is given", () => {
    render(<ErrorState title="Nope" />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("semantic structure", () => {
  it("CardTitle renders a heading by default and honours `as`", () => {
    render(
      <>
        <CardTitle>Bookings</CardTitle>
        <CardTitle as="h3">Nested</CardTitle>
      </>,
    );
    expect(
      screen.getByRole("heading", { level: 2, name: "Bookings" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: "Nested" }),
    ).toBeInTheDocument();
  });

  it("TableHead defaults to scope=col", () => {
    render(
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>When</TableHead>
          </TableRow>
        </TableHeader>
      </Table>,
    );
    expect(screen.getByRole("columnheader", { name: "When" })).toHaveAttribute(
      "scope",
      "col",
    );
  });
});

describe("Dialog", () => {
  it("is labelled by its heading, moves focus in, and restores it on close", async () => {
    const onClose = vi.fn();
    function Harness({ open }: { open: boolean }) {
      return (
        <>
          <button>Opener</button>
          <Dialog
            open={open}
            onClose={onClose}
            title="Book an appointment"
            description="Pick a slot."
          >
            <button>Confirm</button>
          </Dialog>
        </>
      );
    }
    const { rerender } = render(<Harness open={false} />);
    screen.getByRole("button", { name: "Opener" }).focus();
    rerender(<Harness open />);
    const dialog = screen.getByRole("dialog", {
      name: "Book an appointment",
    });
    expect(dialog).toHaveAccessibleDescription("Pick a slot.");
    expect(dialog.contains(document.activeElement)).toBe(true);
    rerender(<Harness open={false} />);
    expect(screen.getByRole("button", { name: "Opener" })).toHaveFocus();
  });

  it("closes on Escape", async () => {
    const onClose = vi.fn();
    render(
      <Dialog open onClose={onClose} title="T">
        <button>Inside</button>
      </Dialog>,
    );
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });
});
