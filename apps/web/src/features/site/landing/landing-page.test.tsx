import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { HarnessApi } from "@/api/client";
import { renderPanel } from "@/test/render";

import { LandingPage } from "./index";

afterEach(() => localStorage.clear());

const LOCKED: Partial<HarnessApi> = {
  getSession: async () => ({ required: true, authenticated: false }),
};
const show = (methods = LOCKED) => renderPanel(<LandingPage />, methods);

describe("LandingPage", () => {
  it("offers the first admin while setup is open", async () => {
    show({ getSession: async () => ({ required: true, authenticated: false, setup: "open" }) });
    const links = await screen.findAllByRole("link", { name: /Create the first admin/ });
    expect(links[0]).toHaveAttribute("href", "/setup");
  });

  it("sends a signed-out visitor to their organisation’s sign-in", async () => {
    show({
      getSession: async () => ({
        required: true,
        authenticated: false,
        organisation: { slug: "alpha", name: "Alpha Desk" },
      }),
    });
    await waitFor(() => {
      expect(screen.getAllByRole("link", { name: /^Sign in$/ })[0]).toHaveAttribute(
        "href",
        "/o/alpha",
      );
    });
    expect(screen.queryByRole("link", { name: "Open workspace" })).toBeNull();
  });

  it("opens the workspace for someone who needs no sign-in", async () => {
    show({ getSession: async () => ({ required: false, authenticated: false }) });
    const links = await screen.findAllByRole("link", { name: /Open workspace/ });
    expect(links[0]).toHaveAttribute("href", "/workspace");
  });

  it("refuses a sample order over the limit, and places one only after a yes", async () => {
    const { user } = show();
    expect(screen.getByText("Nothing is placed until you confirm.")).toBeVisible();
    expect(screen.queryByText(/Sent to the practice account/)).toBeNull();

    await user.click(screen.getByRole("button", { name: "75" }));
    expect(screen.getByText(/Refused by your risk limits/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "10" }));
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(screen.getByText(/Sent to the practice account/)).toBeVisible();
  });

  it("shows research and backtest previews with no return figures", async () => {
    const { user } = show();
    await user.click(screen.getByRole("tab", { name: "Research" }));
    await user.click(screen.getByRole("button", { name: "Start research" }));
    expect(screen.getByRole("list", { name: "Points on ZELQORA" })).toBeVisible();

    await user.click(screen.getByRole("tab", { name: "Backtest" }));
    await user.click(screen.getByRole("button", { name: "Run backtest" }));
    const preview = screen.getByRole("figure", { name: /Backtest, preview with sample data/ });
    expect(preview).not.toHaveTextContent("%");
  });

  it("walks the order trace and stops the sample account", async () => {
    const { user } = show();
    await user.click(screen.getByRole("tab", { name: /Paper fill/ }));
    expect(screen.getByText(/waits for the next close of a session/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Stop trading" }));
    expect(screen.getByText(/new ones are refused/)).toBeVisible();
  });

  it("shows one sample lead at a time, with its reasons and timeline", async () => {
    const { user } = show();
    expect(screen.getByRole("article", { name: "ZELQORA" })).toHaveTextContent(
      "What speaks against it",
    );
    await user.click(screen.getByRole("button", { name: "KAVERIN", pressed: false }));
    expect(screen.getByRole("article", { name: "KAVERIN" })).toBeVisible();
    expect(screen.getByRole("figure", { name: /Stock timeline, KAVERIN/ })).toBeVisible();
  });

  it("says what works apart from what is not there, and names no real company", () => {
    const { container } = show();
    const works = screen.getByRole("list", { name: "In the app today" });
    expect(within(works).getByRole("link", { name: "Daily leads" })).toHaveAttribute(
      "href",
      "/features/daily-leads",
    );
    expect(screen.getByRole("list", { name: "Not there" })).toHaveTextContent("Open sign-up");
    expect(container).not.toHaveTextContent(/Reliance|RELIANCE|Infosys|HDFC|TCS/);
  });
});
