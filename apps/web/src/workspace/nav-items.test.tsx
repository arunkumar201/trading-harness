import { screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { createSampleApi } from "@/api/sample";
import { renderPanel } from "@/test/render";

import { AppShell } from "./app-shell";
import { closePalette } from "./palette-store";
import { usePreferences } from "./preferences";

/** A wide window, where the sidebar is part of the page and not a drawer. */
const wide = () =>
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );

const show = (path: string) => {
  window.history.replaceState(null, "", path);
  return renderPanel(
    <AppShell>
      <p>Page</p>
    </AppShell>,
    createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 }),
  );
};

const sidebar = () => within(screen.getByRole("complementary", { name: "Workspace navigation" }));
const banner = () => within(screen.getByRole("banner"));
const group = (name: string) => sidebar().getByRole("button", { name });
const dialog = () => within(screen.getByRole("dialog", { name: "Customize" }));

beforeEach(() => {
  localStorage.clear();
  usePreferences.setState(usePreferences.getInitialState(), true);
  closePalette();
  wide();
});

it("starts Settings and Support closed, and remembers what was opened", async () => {
  const { user } = show("/workspace");
  expect(sidebar().getByRole("button", { name: "Watchlist" })).toBeVisible();
  expect(sidebar().queryByRole("link", { name: "Brokers" })).toBeNull();
  expect(sidebar().queryByRole("link", { name: "Help" })).toBeNull();
  await user.click(group("Settings"));
  expect(sidebar().getByRole("link", { name: "Brokers" })).toBeVisible();
  await user.click(group("Markets & Trading"));
  expect(sidebar().queryByRole("button", { name: "Watchlist" })).toBeNull();
  expect(usePreferences.getState().navOpen).toEqual({ settings: true, markets: false });
});

it("keeps the group of the current page open, with names that match the page titles", async () => {
  usePreferences.setState({ navOpen: { settings: false } });
  const { user } = show("/account/alerts");
  const here = sidebar().getByRole("link", { name: /^Where alerts go/ });
  expect(here).toHaveAttribute("data-active", "true");
  await user.click(group("Settings"));
  expect(here).toBeVisible();
  for (const name of [
    "Password and sign-in",
    "Where you’re signed in",
    "Your alerts",
    "Your data",
  ]) {
    expect(sidebar().getByRole("link", { name })).toBeVisible();
  }
});

it("says that a locked page is for admins", () => {
  window.history.replaceState(null, "", "/account");
  renderPanel(
    <AppShell>
      <p>Page</p>
    </AppShell>,
    {
      ...createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 }),
      getSession: async () => ({ required: true, authenticated: true, role: "viewer" }),
    },
  );
  return vi.waitFor(() =>
    expect(sidebar().getByRole("link", { name: /Users/ })).toHaveTextContent("(for admins)"),
  );
});

it("shows every item in the rail", () => {
  localStorage.setItem("harness.sidebar-open", "false");
  show("/workspace");
  expect(sidebar().getByRole("link", { name: "Brokers" })).toBeInTheDocument();
  expect(sidebar().getByRole("link", { name: "Landing Preview" })).toBeInTheDocument();
  expect(sidebar().queryByRole("button", { name: "Settings" })).toBeNull();
});

it("has search, Assistant and Goals on an account page", async () => {
  const { user } = show("/account");
  expect(banner().getByRole("button", { name: /Search or run/ })).toBeVisible();
  expect(banner().getByRole("button", { name: "Goals" })).toBeVisible();
  await user.keyboard("{Control>}k{/Control}");
  const palette = await screen.findByRole("dialog", { name: "Search or run" });
  for (const name of ["Open Brokers", "Open Plan and usage", "Open Help", "Open Trading Desk"]) {
    expect(within(palette).getByRole("option", { name })).toBeInTheDocument();
  }
  await user.keyboard("{Escape}");
  await user.click(banner().getByRole("button", { name: "Assistant" }));
  expect(window.location.pathname + window.location.search).toBe("/workspace?view=assistant");
});

it("goes to the workspace for a panel chosen in the search of an account page", async () => {
  const { user } = show("/account");
  await user.keyboard("{Control>}k{/Control}Open News{Enter}");
  expect(window.location.pathname + window.location.search).toBe("/workspace?panel=news");
});

it("hides an item from the sidebar, keeps it in search, and shows all again", async () => {
  const { user } = show("/workspace");
  await user.click(banner().getByRole("button", { name: "Customize" }));
  expect(dialog().getByRole("button", { name: "Show all" })).toBeDisabled();
  await user.click(dialog().getByRole("switch", { name: "Show Screener in the sidebar" }));
  await user.keyboard("{Escape}");
  expect(sidebar().queryByRole("button", { name: "Screener" })).toBeNull();

  await user.keyboard("{Control>}k{/Control}Screener");
  expect(await screen.findByRole("option", { name: "Open Screener" })).toBeInTheDocument();
  await user.keyboard("{Escape}");

  await user.click(banner().getByRole("button", { name: "Customize" }));
  await user.click(dialog().getByRole("button", { name: "Show all" }));
  await user.keyboard("{Escape}");
  expect(sidebar().getByRole("button", { name: "Screener" })).toBeVisible();
});

it("has the other top bar actions in one menu, for a phone", async () => {
  const { user } = show("/account");
  await user.click(banner().getByRole("button", { name: "More actions" }));
  const names = screen.getAllByRole("menuitem").map((item) => item.textContent.trim());
  expect(names).toEqual(["Assistant", "Goals", "Customize", "Layouts", "Use the light theme"]);
  await user.click(screen.getByRole("menuitem", { name: "Customize" }));
  expect(await screen.findByRole("dialog", { name: "Customize" })).toBeVisible();
  await user.keyboard("{Escape}");
  await vi.waitFor(() =>
    expect(banner().getByRole("button", { name: "More actions" })).toHaveFocus(),
  );
});
