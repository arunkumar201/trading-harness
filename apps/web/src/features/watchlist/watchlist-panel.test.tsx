import { act, screen, waitFor, within } from "@testing-library/react";
import { Toaster } from "sonner";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import type { Instrument } from "@/api/types";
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
const backend: Partial<HarnessApi> = {
  listInstruments: () => Promise.resolve({ instruments, meta: SAMPLE_META }),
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

it("shows names and live prices", async () => {
  const { tick } = renderPanel(<WatchlistPanel />, backend);
  expect(await screen.findByText("Tata Consultancy Services")).toBeVisible();
  tick(makeQuote("TCS", 104.5));
  expect(row("TCS")).toHaveTextContent("104.50");
  expect(row("TCS")).toHaveTextContent("+4.50%");
});

it("redraws only the price cells on a tick", async () => {
  const { tick } = renderPanel(<WatchlistPanel />, backend);
  await screen.findByText("Infosys");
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
  await user.type(screen.getByRole("combobox"), "tcs");
  expect(await screen.findByText(/The symbol list didn't load/)).toBeVisible();
});

it("keeps several watchlists by name", async () => {
  const { user } = renderPanel(<WatchlistPanel />, backend);
  await user.click(screen.getByRole("button", { name: "Watchlist: Main. Choose another" }));
  await user.click(screen.getByRole("menuitem", { name: "New watchlist" }));
  await user.type(screen.getByLabelText("Name"), "main{Enter}");
  expect(screen.getByRole("alert")).toHaveTextContent("There is a watchlist named main already.");
  await user.clear(screen.getByLabelText("Name"));
  await user.type(screen.getByLabelText("Name"), "Metals{Enter}");
  expect(await screen.findByText("Your watchlist is empty")).toBeVisible();
  await user.type(screen.getByRole("combobox"), "tata steel{Enter}");
  expect(row("TATASTEEL")).toBeVisible();

  await user.click(screen.getByRole("button", { name: "Watchlist: Metals. Choose another" }));
  await user.click(screen.getByRole("menuitemradio", { name: /^Main/ }));
  expect(row("RELIANCE")).toBeVisible();
  expect(screen.queryByRole("button", { name: /^TATASTEEL/ })).toBeNull();
  expect(usePreferences.getState().watchlists).toEqual([
    { name: "Metals", symbols: ["TATASTEEL"] },
  ]);
});

it("finds an index and watches it, with no way to buy it", async () => {
  const index = {
    symbol: "INDEX:SAMPLE",
    name: "Sample Market Index",
    sector: "",
    exchange: "INDEX",
    isin: null,
  };
  const { user } = renderPanel(<WatchlistPanel />, {
    listInstruments: () => Promise.resolve({ instruments, indices: [index], meta: SAMPLE_META }),
  });
  await screen.findByText("Infosys");
  await user.type(screen.getByRole("combobox"), "index sam{Enter}");
  expect(watched()).toContain("INDEX:SAMPLE");
  await user.click(screen.getByRole("button", { name: "Actions for SAMPLE INDEX" }));
  expect(await screen.findByRole("menuitem", { name: "Remove" })).toBeVisible();
  expect(screen.queryByRole("menuitem", { name: "Buy" })).toBeNull();
});
