import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { ScreenerRow } from "@/api/types";
import { renderPanel, SAMPLE_META } from "@/test/render";

import { usePreferences } from "@/workspace/preferences";

import { ScreenerPanel } from "./index";

const make = (symbol: string, change_pct: number, sector: string): ScreenerRow => ({
  symbol,
  name: `${symbol} Limited`,
  sector,
  last: 100,
  change_pct,
  volume: 250_000,
  volume_ratio: 1,
  delivery_pct: 50,
  rsi_14: 50,
  sma_50: 80,
  high_52w: 200,
  low_52w: 50,
});
const rows = [
  make("AAA", 1, "IT"),
  make("BBB", 3, "Oil & Gas"),
  make("CCC", -2, "Oil & Gas"),
  make("BSE:AAA", 2, "IT"),
];

async function openAt(search: string) {
  window.history.replaceState(null, "", `/${search}`);
  const result = renderPanel(<ScreenerPanel />, {
    getScreener: async () => ({ rows, flows: null, meta: SAMPLE_META }),
  });
  await screen.findByRole("status");
  await screen.findByText(/ match$/);
  return result;
}
const params = () => Object.fromEntries(new URLSearchParams(window.location.search));
const heads = () =>
  screen.getAllByRole("columnheader", { hidden: true }).map((head) => head.textContent);
const order = () =>
  [...document.querySelectorAll<HTMLElement>("[data-symbol]")].map((el) => el.dataset.symbol);

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  // jsdom has no layout, and the virtual list draws only what fits.
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
});

it("opens the filters and the order of the address", async () => {
  await openAt("?screen_exchange=all&screen_text=a&screen_sector=IT&screen_sort=-change_pct");
  await waitFor(() => expect(order()).toEqual(["AAA", "BSE:AAA"]));
  expect(screen.getByRole("searchbox")).toHaveValue("a");
  expect(screen.getByRole("combobox", { name: "Exchange" })).toHaveTextContent("All");
  expect(screen.getByRole("combobox", { name: "Sector" })).toHaveTextContent("IT");
});

it("opens the quick filters of the address", async () => {
  await openAt("?screen_presets=gainers,above_sma");
  await waitFor(() => expect(order()).toEqual(["BBB", "AAA"]));
  for (const name of ["Gainers", "Above SMA 50"]) {
    expect(screen.getByRole("button", { name })).toHaveAttribute("aria-pressed", "true");
  }
});

it("writes each filter to the address, without a step in the history", async () => {
  const { user } = await openAt("");
  const entries = window.history.length;
  await user.type(screen.getByRole("searchbox"), "b lim");
  await user.click(screen.getByRole("button", { name: "Losers" }));
  await user.click(screen.getByRole("combobox", { name: "Sector" }));
  await user.click(await screen.findByRole("option", { name: "Oil & Gas" }));
  await waitFor(() =>
    expect(params()).toEqual({
      screen_text: "b lim",
      screen_presets: "losers",
      screen_sector: "Oil & Gas",
      screen_sort: "-change_pct",
    }),
  );
  await user.clear(screen.getByRole("searchbox"));
  await user.click(within(screen.getByRole("columnheader", { name: "RSI" })).getByRole("button"));
  await waitFor(() => expect(params()).toMatchObject({ screen_sort: "rsi_14" }));
  expect(params()).not.toHaveProperty("screen_text");
  expect(window.history.length).toBe(entries);
});

it("falls back for values it doesn't know", async () => {
  const text = "x".repeat(5000);
  await openAt(
    `?screen_exchange=NYSE&screen_text=${text}&screen_sector=Nowhere&screen_sort=-toString` +
      "&screen_presets=constructor,%3Cscript%3E",
  );
  await waitFor(() => expect(order()).toEqual(["BBB", "AAA", "CCC"]));
  expect(screen.getByRole("searchbox")).toHaveValue("");
  expect(screen.getByRole("combobox", { name: "Sector" })).toHaveTextContent("All sectors");
});

it("takes the last of two quick filters that shut each other out", async () => {
  await openAt("?screen_presets=gainers,losers,losers,losers");
  await waitFor(() => expect(order()).toEqual(["CCC"]));
  expect(screen.getByRole("button", { name: "Gainers" })).toHaveAttribute("aria-pressed", "false");
});

it("saves the filters under a name and opens them again", async () => {
  const { user } = await openAt("?screen_sector=IT&screen_sort=-change_pct");
  await user.click(screen.getByRole("button", { name: "Saved screens" }));
  await user.type(screen.getByLabelText("Save the filters shown now as"), "Slow IT{Enter}");
  await user.keyboard("{Escape}");
  await user.click(screen.getByRole("button", { name: "Losers" }));
  await user.click(screen.getByRole("button", { name: "Saved screens" }));
  await user.click(screen.getByRole("button", { name: "Slow IT" }));
  await waitFor(() =>
    expect(params()).toEqual({ screen_sector: "IT", screen_sort: "-change_pct" }),
  );
  // The button says which one is open.
  expect(screen.getByRole("button", { name: "Slow IT" })).toBeVisible();
});

it("shows the columns that someone chose, and as many as fit again", async () => {
  const { user } = await openAt("");
  act(() => usePreferences.getState().setColumns("screener", ["last", "sector"]));
  expect(heads()).toEqual(["Symbol", "Last", "Sector", "Watchlist"]);
  await user.click(screen.getByRole("button", { name: "Choose columns" }));
  await user.click(screen.getByRole("menuitemcheckbox", { name: "Last" }));
  expect(heads()).toEqual(["Symbol", "Sector", "Watchlist"]);
  await user.click(screen.getByRole("menuitemcheckbox", { name: "As many as fit" }));
  expect(heads()).toContain("Volume");
});
