import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { LandingPage } from "./index";

afterEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  usePreferences.setState({ theme: "dark" });
  document.documentElement.classList.remove("dark");
});

describe("LandingPage", () => {
  it("renders on a light editorial surface by default and toggles light/dark via preferences", async () => {
    const { container, user } = renderPanel(<LandingPage />, {
      getSession: async () => ({ required: true, authenticated: false }),
    });

    const surface = container.querySelector("[data-surface]");
    expect(surface).toHaveAttribute("data-surface", "light");

    const toggle = screen.getByRole("button", { name: "Use the dark theme" });
    await user.click(toggle);

    expect(surface).toHaveAttribute("data-surface", "dark");
    expect(usePreferences.getState().theme).toBe("dark");
    expect(screen.getByRole("button", { name: "Use the light theme" })).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Use the light theme" }));
    expect(surface).toHaveAttribute("data-surface", "light");
    expect(usePreferences.getState().theme).toBe("light");
  });

  it("lets the risk rules wrap, so that none is cut off or wider than a phone", async () => {
    renderPanel(<LandingPage />, {
      getSession: async () => ({ required: true, authenticated: false }),
    });
    const rule = await screen.findByText("Concentration bounds checked on portfolio NAV");
    expect(rule).not.toHaveClass("truncate");
  });

  it("shows Create first admin workspace CTA when setup is open", async () => {
    renderPanel(<LandingPage />, {
      getSession: async () => ({ required: true, authenticated: false, setup: "open" }),
    });

    const ctas = await screen.findAllByRole("link", { name: /Create first admin workspace/ });
    expect(ctas[0]).toHaveAttribute("href", "/setup");
    expect(screen.getAllByRole("link", { name: /Join with invitation/ })[0]).toHaveAttribute(
      "href",
      "/join",
    );
  });

  it("shows Sign in CTA pointing to organisation slug when unauthenticated", async () => {
    renderPanel(<LandingPage />, {
      getSession: async () => ({
        required: true,
        authenticated: false,
        organisation: { slug: "alpha", name: "Alpha Desk" },
      }),
    });

    await waitFor(() => {
      const signInLinks = screen.getAllByRole("link", { name: /^Sign in$/ });
      expect(signInLinks[0]).toHaveAttribute("href", "/o/alpha");
    });
    expect(screen.queryByRole("link", { name: "Open Workspace" })).toBeNull();
  });

  it("shows Open Workspace CTA when authenticated or no login required", async () => {
    renderPanel(<LandingPage />, {
      getSession: async () => ({ required: false, authenticated: false }),
    });

    const openLinks = await screen.findAllByRole("link", { name: /Open Workspace/ });
    expect(openLinks[0]).toHaveAttribute("href", "/workspace");
  });

  it("supports interactive sample preview switching and risk-limit checks", async () => {
    const { user } = renderPanel(<LandingPage />, {
      getSession: async () => ({ required: true, authenticated: false }),
    });

    expect(screen.getByText("Sample preview")).toBeVisible();
    expect(screen.getByText(/Risk check passed: BUY 25 ZELQORA/)).toBeVisible();

    await user.click(screen.getByRole("button", { name: "75" }));
    expect(screen.getByText(/Blocked by risk engine/)).toBeVisible();

    await user.click(screen.getByRole("tab", { name: /KAVERIN/ }));
    expect(screen.getByText(/Risk check passed: BUY 75 KAVERIN/)).toBeVisible();

    await user.click(screen.getByRole("button", { name: "SELL" }));
    expect(screen.getByText(/Risk check passed: SELL 75 KAVERIN/)).toBeVisible();
  });

  it("names no real company beside an invented claim, and calls no data live", async () => {
    const { container, user } = renderPanel(<LandingPage />, {
      getSession: async () => ({ required: true, authenticated: false }),
    });
    for (const tab of screen.getAllByRole("tab")) {
      await user.click(tab);
      expect(container).not.toHaveTextContent(
        /RELIANCE|Reliance|TCS|Tata|HDFC|INFY|Infosys|Live market bars/,
      );
      expect(container).toHaveTextContent("Invented company");
    }
    const market = screen.getByText(/India Cash Equities/).parentElement?.parentElement;
    expect(market).not.toHaveTextContent("Active");
  });

  it("links to risk, terms, and privacy notices in the footer", async () => {
    renderPanel(<LandingPage />, {
      getSession: async () => ({ required: true, authenticated: false }),
    });

    expect(screen.getAllByRole("link", { name: "Risk notice" }).at(-1)).toHaveAttribute(
      "href",
      "/legal/risk",
    );
    expect(screen.getByRole("link", { name: "Terms" })).toHaveAttribute("href", "/legal/terms");
    expect(screen.getByRole("link", { name: "Privacy" })).toHaveAttribute("href", "/legal/privacy");
  });
});
