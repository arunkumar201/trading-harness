import { act, screen, waitFor, within } from "@testing-library/react";
import { Toaster } from "sonner";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import type { Instrument, MarketOverview, MarketRegime } from "@/api/types";
import { makeQuote, renderPanel, SAMPLE_META } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { WatchlistPanel } from "./index";

// The menu is a plain child of the row, so it renders exactly when its row does.
const rowRenders = vi.hoisted(() => ({ count: 0 }));
vi.mock(import("./row-menu"), async (original) => {
  const { RowMenu } = await original();
  return {
    RowMenu: (props) => {
      rowRenders.count++;
      return <RowMenu {...props} />;
    },
  };
});

const instrument = (symbol: string, name: string): Instrument => ({
  symbol,
  name,
  sector: "Any",
  exchange: "NSE",
  isin: null,
});
const instruments = [
  instrument("RELIANCE", "Reliance Industries"),
  instrument("TCS", "Tata Consultancy Services"),
  instrument("INFY", "Infosys"),
  instrument("TATASTEEL", "Tata Steel"),
];
const overview: MarketOverview = {
  meta: SAMPLE_META,
  breadth: { advances: 31, declines: 17, unchanged: 2 },
  sectors: [],
  movers: { gainers: [], losers: [] },
  index: { name: "Index", points: [] },
};
const regime: MarketRegime = {
  state: "bearish",
  index: "Index",
  trend_pct: -3.1,
  volatility_pct: 0.84,
  usual_volatility_pct: 0.79,
  volatility_ratio: 1.06,
  sessions: 272,
  members: 50,
  meta: SAMPLE_META,
};
const backend: Partial<HarnessApi> = {
  listInstruments: () => Promise.resolve({ instruments, meta: SAMPLE_META }),
  getOverview: () => Promise.resolve(overview),
};

const initial = usePreferences.getState();
beforeEach(() => {
  usePreferences.setState({ watchlist: ["RELIANCE", "TCS", "INFY"], symbol: "RELIANCE" });
});
afterEach(() => {
  usePreferences.setState(initial, true);
  useIntents.setState({ ticket: null });
});

const row = (symbol: string) => screen.getByRole("button", { name: new RegExp(`^${symbol}`) });
const focusRow = (symbol: string) => act(() => row(symbol).focus());
const found = () => screen.getAllByRole("option").map((option) => option.textContent);
const watched = () => usePreferences.getState().watchlist;

it("shows names, live prices and the market line", async () => {
  const { tick } = renderPanel(<WatchlistPanel />, backend);
  expect(await screen.findByText("Tata Consultancy Services")).toBeVisible();
  expect(await screen.findByText("31")).toBeVisible();
  expect(screen.getByText("17")).toBeVisible();
  expect(screen.getByText("Sample")).toBeVisible();
  tick(makeQuote("TCS", 104.5));
  expect(row("TCS")).toHaveTextContent("104.50");
  expect(row("TCS")).toHaveTextContent("+4.50%");
});

it("shows the market regime with its day, its figures and that it is sample data", async () => {
  renderPanel(<WatchlistPanel />, { ...backend, getRegime: () => Promise.resolve(regime) });
  const line = screen.getByRole("region", { name: "Market regime" });
  expect(within(line).getByRole("status")).toHaveTextContent("Loading market regime");
  expect(await within(line).findByText("Bearish")).toBeVisible();
  expect(line).toHaveTextContent("Close of 22 Dec 2026");
  expect(line).toHaveTextContent("Trend-3.10%");
  expect(line).toHaveTextContent("Volatility0.84% (usually 0.79%)");
  expect(within(line).getByText("Sample")).toBeVisible();
});

it("has no sample badge on a real regime, and says when there is too little history", async () => {
  const young = {
    ...regime,
    state: "unknown" as const,
    trend_pct: null,
    volatility_pct: null,
    sessions: 40,
    meta: { ...SAMPLE_META, synthetic: false },
  };
  renderPanel(<WatchlistPanel />, { ...backend, getRegime: () => Promise.resolve(young) });
  const line = screen.getByRole("region", { name: "Market regime" });
  expect(await within(line).findByText("Not known yet")).toBeVisible();
  expect(line).toHaveTextContent("There are only 40 sessions of history, too few to tell.");
  expect(within(line).queryByText("Sample")).not.toBeInTheDocument();
});

it("offers to load the regime again when it fails", async () => {
  const getRegime = vi
    .fn<HarnessApi["getRegime"]>()
    .mockRejectedValueOnce(new Error("down"))
    .mockResolvedValue(regime);
  const { user } = renderPanel(<WatchlistPanel />, { ...backend, getRegime });
  const line = screen.getByRole("region", { name: "Market regime" });
  expect(await within(line).findByRole("alert")).toHaveTextContent("Market regime didn't load.");
  await user.click(within(line).getByRole("button", { name: "Try again" }));
  expect(await within(line).findByText("Bearish")).toBeVisible();
});

it("redraws only the price cells on a tick", async () => {
  const { tick } = renderPanel(<WatchlistPanel />, backend);
  await screen.findByText("Infosys");
  await screen.findByText("31");
  const before = rowRenders.count;
  expect(before).toBeGreaterThan(0);
  for (let i = 1; i <= 20; i++) tick(makeQuote("TCS", 100 + i, { time: i }));
  expect(row("TCS")).toHaveTextContent("120.00");
  expect(rowRenders.count).toBe(before);
});

it("asks the live stream for the symbols in the list", async () => {
  const streamQuotes = vi.fn<HarnessApi["streamQuotes"]>(() => () => {});
  renderPanel(<WatchlistPanel />, { ...backend, streamQuotes });
  await waitFor(() =>
    expect(streamQuotes).toHaveBeenCalledWith(["INFY", "RELIANCE", "TCS"], expect.anything()),
  );
});

it("selects a row by click and by Enter, and marks it", async () => {
  const { user } = renderPanel(<WatchlistPanel />, backend);
  expect(row("RELIANCE")).toHaveAttribute("aria-current", "true");
  await user.click(row("INFY"));
  expect(row("INFY")).toHaveAttribute("aria-current", "true");
  expect(row("RELIANCE")).not.toHaveAttribute("aria-current");
  await user.keyboard("{ArrowUp}{Enter}");
  expect(usePreferences.getState().symbol).toBe("TCS");
});

it("moves focus with the arrow keys and keeps one tab stop", async () => {
  const { user } = renderPanel(<WatchlistPanel />, backend);
  focusRow("RELIANCE");
  await user.keyboard("{ArrowDown}");
  expect(row("TCS")).toHaveFocus();
  expect(row("TCS")).toHaveAttribute("tabindex", "0");
  expect(row("RELIANCE")).toHaveAttribute("tabindex", "-1");
  await user.keyboard("{End}{ArrowDown}");
  expect(row("INFY")).toHaveFocus();
});

it("reorders with Alt and the arrow keys, keeps focus and says the new place", async () => {
  const { user } = renderPanel(<WatchlistPanel />, backend);
  focusRow("INFY");
  await user.keyboard("{Alt>}{ArrowUp}{/Alt}");
  expect(watched()).toEqual(["RELIANCE", "INFY", "TCS"]);
  expect(row("INFY")).toHaveFocus();
  expect(screen.getByText("INFY is now 2 of 3")).toBeInTheDocument();
});

it("removes with Delete and puts the row back in its place with Undo", async () => {
  const { user } = renderPanel(
    <>
      <WatchlistPanel />
      <Toaster />
    </>,
    backend,
  );
  focusRow("TCS");
  await user.keyboard("{Delete}");
  expect(watched()).toEqual(["RELIANCE", "INFY"]);
  expect(row("INFY")).toHaveFocus();
  await user.click(await screen.findByRole("button", { name: "Undo" }));
  expect(watched()).toEqual(["RELIANCE", "TCS", "INFY"]);
});

it("opens the ticket with B and S, but leaves Ctrl+S alone", async () => {
  const { user } = renderPanel(<WatchlistPanel />, backend);
  focusRow("TCS");
  await user.keyboard("{Control>}s{/Control}");
  expect(useIntents.getState().ticket).toBeNull();
  await user.keyboard("b");
  expect(useIntents.getState().ticket).toMatchObject({ symbol: "TCS", side: "BUY" });
  await user.keyboard("s");
  expect(useIntents.getState().ticket).toMatchObject({ symbol: "TCS", side: "SELL" });
});

it("offers the same actions in a menu for the mouse", async () => {
  const { user } = renderPanel(<WatchlistPanel />, backend);
  await user.click(screen.getByRole("button", { name: "Actions for TCS" }));
  await user.click(await screen.findByRole("menuitem", { name: "Move up" }));
  expect(watched()).toEqual(["TCS", "RELIANCE", "INFY"]);
  await user.click(screen.getByRole("button", { name: "Actions for TCS" }));
  await user.click(await screen.findByRole("menuitem", { name: "Remove" }));
  expect(watched()).toEqual(["RELIANCE", "INFY"]);
});

it("finds a symbol by company name and adds it", async () => {
  const { user } = renderPanel(<WatchlistPanel />, backend);
  await screen.findByText("Infosys");
  const box = screen.getByRole("combobox", { name: "Add a symbol to the watchlist" });
  await user.type(box, "tata");
  const options = within(screen.getByRole("listbox")).getAllByRole("option");
  expect(options.map((option) => option.textContent)).toEqual([
    "TATASTEEL NSETata Steel",
    "TCS NSETata Consultancy ServicesIn list",
  ]);
  await user.keyboard("{Enter}");
  expect(watched()).toEqual(["RELIANCE", "TCS", "INFY", "TATASTEEL"]);
  expect(box).toHaveValue("");
  expect(box).toHaveFocus();
  await user.type(box, "zzz");
  expect(screen.getByText("No symbol or company matches.")).toBeVisible();
});

it("finds both listings, NSE first, or those of the exchange that is typed", async () => {
  const bse = instruments.map((nse) => ({ ...nse, symbol: `BSE:${nse.symbol}`, exchange: "BSE" }));
  const { user } = renderPanel(<WatchlistPanel />, {
    ...backend,
    listInstruments: () =>
      Promise.resolve({ instruments: [...bse, ...instruments], meta: SAMPLE_META }),
  });
  await screen.findByText("Infosys");
  const box = screen.getByRole("combobox");
  await user.type(box, "infy");
  expect(found()).toEqual(["INFY NSEInfosysIn list", "INFY BSEInfosys"]);
  for (const text of ["bse tata steel", "BSE:TATAS"]) {
    await user.clear(box);
    await user.type(box, text);
    expect(found()).toEqual(["TATASTEEL BSETata Steel"]);
  }
  await user.keyboard("{Enter}");
  expect(watched()).toContain("BSE:TATASTEEL");
  expect(row("TATASTEEL BSE")).toHaveTextContent("Tata Steel");
});

it("says what to do when the list is empty and when lookups fail", async () => {
  usePreferences.setState({ watchlist: [] });
  const { user } = renderPanel(<WatchlistPanel />);
  expect(screen.getByText("Your watchlist is empty")).toBeVisible();
  expect(await screen.findByText(/Market summary didn't load/)).toBeVisible();
  await user.type(screen.getByRole("combobox"), "tcs");
  expect(await screen.findByText(/The symbol list didn't load/)).toBeVisible();
});

it("counts the market again each minute, beside prices that move", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let advances = 3;
  renderPanel(<WatchlistPanel />, {
    getOverview: async () => ({
      meta: SAMPLE_META,
      breadth: { advances, declines: 1, unchanged: 0 },
      sectors: [],
      movers: { gainers: [], losers: [] },
      index: { name: "Index", points: [] },
    }),
  });
  expect(await screen.findByText("3")).toBeVisible();
  advances = 7;
  await act(() => vi.advanceTimersByTimeAsync(61_000));
  expect(await screen.findByText("7")).toBeVisible();
  vi.useRealTimers();
});
