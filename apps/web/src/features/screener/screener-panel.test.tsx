import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { ScreenerRow } from "@/api/types";
import { makeQuote, renderPanel, SAMPLE_META } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { ScreenerPanel } from "./index";

const make = (symbol: string, extra: Partial<ScreenerRow> = {}): ScreenerRow => ({
  symbol,
  name: `${symbol} Limited`,
  sector: "IT",
  last: 100,
  change_pct: 0,
  volume: 250_000,
  volume_ratio: 1,
  delivery_pct: 50,
  rsi_14: 50,
  sma_50: 80,
  high_52w: 200,
  low_52w: 50,
  ...extra,
});
const rows = [
  make("AAA", { change_pct: 1 }),
  make("BBB", { change_pct: 3, rsi_14: 75 }),
  make("CCC", { change_pct: -2, rsi_14: 25, sector: "Bank" }),
];
const backend = (list = rows): Partial<HarnessApi> => ({
  getScreener: () => Promise.resolve({ rows: list, flows: null, meta: SAMPLE_META }),
});

const initial = usePreferences.getState();
beforeEach(() => {
  // jsdom has no layout, and the virtual list draws only what fits.
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
  usePreferences.setState({ watchlist: ["AAA"], symbol: "AAA" });
});
afterEach(() => usePreferences.setState(initial, true));

const table = () => screen.findByRole("table", { name: "Screener results" });
const order = () =>
  [...document.querySelectorAll<HTMLElement>("[data-symbol]")].map((el) => el.dataset.symbol);
const header = () => screen.getByRole("columnheader", { name: "RSI" });

it("lists stocks from the biggest gain down, and says how old and how real they are", async () => {
  renderPanel(<ScreenerPanel />, backend());
  await table();
  expect(order()).toEqual(["BBB", "AAA", "CCC"]);
  expect(screen.getByText("3 of 3 match")).toBeVisible();
  expect(screen.getByText("Sample data")).toBeVisible();
  const age = screen.getByText(/Filters use the close of 22 Dec 2026/);
  expect(age).toHaveAttribute("title", expect.stringMatching(/Loaded \d\d:\d\d:\d\d/));
});

it("sorts from the headers and tells assistive technology", async () => {
  const { user } = renderPanel(<ScreenerPanel />, backend());
  await table();
  expect(header()).not.toHaveAttribute("aria-sort");
  await user.click(within(header()).getByRole("button"));
  expect(header()).toHaveAttribute("aria-sort", "descending");
  expect(order()).toEqual(["BBB", "AAA", "CCC"]);
  await user.click(within(header()).getByRole("button"));
  expect(header()).toHaveAttribute("aria-sort", "ascending");
  expect(order()).toEqual(["CCC", "AAA", "BBB"]);
});

it("filters by preset, sector and text, and can clear them", async () => {
  const { user } = renderPanel(<ScreenerPanel />, backend());
  await table();
  await user.click(screen.getByRole("button", { name: "Losers" }));
  expect(order()).toEqual(["CCC"]);
  await user.click(screen.getByRole("button", { name: "Gainers" }));
  expect(screen.getByRole("button", { name: "Losers" })).toHaveAttribute("aria-pressed", "false");
  expect(screen.getByText("2 of 3 match")).toBeVisible();
  await user.click(screen.getByRole("combobox", { name: "Sector" }));
  await user.click(await screen.findByRole("option", { name: "Bank" }));
  expect(screen.getByText("No stock matches these filters")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Clear filters" }));
  await user.type(screen.getByRole("searchbox"), "bbb lim");
  expect(order()).toEqual(["BBB"]);
});

it("shows one exchange at a time, or both with the exchange beside each name", async () => {
  const both = [...rows, make("BSE:AAA", { change_pct: 1 }), make("BSE:BBB", { change_pct: -1 })];
  const { user } = renderPanel(<ScreenerPanel />, backend(both));
  await table();
  const choose = async (name: string) => {
    await user.click(screen.getByRole("combobox", { name: "Exchange" }));
    await user.click(await screen.findByRole("option", { name }));
  };
  expect(order()).toEqual(["BBB", "AAA", "CCC"]);
  expect(screen.getByText("3 of 3 match")).toBeVisible();
  await choose("BSE");
  expect(order()).toEqual(["BSE:AAA", "BSE:BBB"]);
  expect(screen.getByText("2 of 2 match")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Add BBB BSE to watchlist" }));
  expect(usePreferences.getState().watchlist).toEqual(["AAA", "BSE:BBB"]);
  await choose("All");
  expect(screen.getByText("5 of 5 match")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "AAA BSE" }));
  expect(usePreferences.getState().symbol).toBe("BSE:AAA");
  expect(screen.getByRole("button", { name: "AAA NSE" })).not.toHaveAttribute("aria-current");
});

it("says so when the data has nothing from the chosen exchange", async () => {
  const { user } = renderPanel(<ScreenerPanel />, backend());
  await table();
  await user.click(screen.getByRole("combobox", { name: "Exchange" }));
  await user.click(await screen.findByRole("option", { name: "BSE" }));
  expect(screen.getByText("The screener has no BSE stocks")).toBeVisible();
});

it("shows live prices without moving the rows", async () => {
  const { tick } = renderPanel(<ScreenerPanel />, backend());
  await table();
  tick(makeQuote("CCC", 150));
  const row = screen.getByRole("button", { name: "CCC" }).closest("tr");
  expect(row).toHaveTextContent("150.00");
  // The change is the one that the order goes by.
  expect(row).not.toHaveTextContent("+50.00%");
  expect(order()).toEqual(["BBB", "AAA", "CCC"]);
});

it("takes a new snapshot only when asked", async () => {
  const getScreener = vi
    .fn<HarnessApi["getScreener"]>()
    .mockResolvedValueOnce({ rows, flows: null, meta: SAMPLE_META })
    .mockResolvedValueOnce({ rows: rows.slice(0, 1), flows: null, meta: SAMPLE_META })
    .mockRejectedValueOnce(new ApiError("down", "The backend is down."));
  const { user } = renderPanel(<ScreenerPanel />, { getScreener });
  await table();
  await user.click(screen.getByRole("button", { name: "Refresh the screener" }));
  expect(await screen.findByText("1 of 1 match")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Refresh the screener" }));
  expect(await screen.findByText(/Refresh failed/)).toBeVisible();
  expect(order()).toEqual(["AAA"]);
});

it("selects a stock and changes the watchlist", async () => {
  const { user } = renderPanel(<ScreenerPanel />, backend());
  await table();
  await user.click(screen.getByRole("button", { name: "BBB" }));
  expect(usePreferences.getState().symbol).toBe("BBB");
  expect(screen.getByRole("button", { name: "BBB" })).toHaveAttribute("aria-current", "true");
  await user.click(screen.getByRole("button", { name: "Add BBB to watchlist" }));
  expect(usePreferences.getState().watchlist).toEqual(["AAA", "BBB"]);
  await user.click(screen.getByRole("button", { name: "Remove AAA from watchlist" }));
  expect(usePreferences.getState().watchlist).toEqual(["BBB"]);
});

it("draws only the rows in view of a long list, and streams only those", async () => {
  const many = Array.from({ length: 2500 }, (_, i) =>
    make(`S${String(i).padStart(4, "0")}`, { change_pct: -i }),
  );
  const streamQuotes = vi.fn<HarnessApi["streamQuotes"]>(() => () => {});
  const { user } = renderPanel(<ScreenerPanel />, { ...backend(many), streamQuotes });
  expect(await table()).toHaveAttribute("aria-rowcount", "2501");
  const drawn = order();
  expect(drawn.length).toBeGreaterThan(9);
  expect(drawn.length).toBeLessThan(40);
  const first = screen.getByRole("button", { name: "S0000" });
  expect(first.closest("tr")).toHaveAttribute("aria-rowindex", "2");
  await waitFor(() => expect(streamQuotes).toHaveBeenCalled());
  expect(streamQuotes.mock.lastCall?.[0]).toEqual(drawn);

  act(() => first.focus());
  await user.keyboard("{ArrowDown}{ArrowDown}");
  expect(screen.getByRole("button", { name: "S0002" })).toHaveFocus();
});

it("leaves the focus in the filter after an arrow key at the end of the list", async () => {
  const { user } = renderPanel(<ScreenerPanel />, backend());
  await table();
  act(() => screen.getByRole("button", { name: "BBB" }).focus());
  await user.keyboard("{ArrowUp}");
  const filter = screen.getByRole("searchbox");
  await user.click(filter);
  await user.keyboard("limited");
  expect(filter).toHaveFocus();
  expect(filter).toHaveValue("limited");
});

it("offers another try when loading fails", async () => {
  const getScreener = vi
    .fn<HarnessApi["getScreener"]>()
    .mockRejectedValueOnce(new ApiError("down", "The backend is down."))
    .mockResolvedValueOnce({ rows, flows: null, meta: SAMPLE_META });
  const { user } = renderPanel(<ScreenerPanel />, { getScreener });
  expect(await screen.findByText("The backend is down.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await table()).toBeVisible();
});

it("says what is missing from the list", async () => {
  const issue = "Only the first 250 of 2000 symbols are shown.";
  const getScreener = () =>
    Promise.resolve({ rows, flows: null, meta: { ...SAMPLE_META, issues: [issue] } });
  renderPanel(<ScreenerPanel />, { getScreener });
  await table();
  expect(screen.getByText(issue, { exact: false })).toBeVisible();
});

it("filters by volume and delivery share, and says what institutions bought", async () => {
  const list = [make("AAA", { volume_ratio: 2.5, delivery_pct: 70 }), make("BBB")];
  const flows = { fii_net_cr: -1234.5, dii_net_cr: 987 };
  const { user } = renderPanel(<ScreenerPanel />, {
    getScreener: async () => ({ rows: list, flows, meta: SAMPLE_META }),
  });
  await table();
  expect(screen.getByTitle(/Foreign \(FII\)/)).toHaveTextContent(
    "FII -₹1,234.50 Cr, DII +₹987.00 Cr",
  );
  await user.click(screen.getByRole("button", { name: "Volume over 1.5x usual" }));
  await user.click(screen.getByRole("button", { name: "Delivery over 60%" }));
  expect(order()).toEqual(["AAA"]);
  const row = screen.getByRole("button", { name: "AAA" }).closest("tr");
  expect(row).toHaveTextContent("2.50x");
  expect(row).toHaveTextContent("70.00%");
});

it("says no data, and offers no filter, where none is loaded", async () => {
  renderPanel(<ScreenerPanel />, backend([make("AAA", { delivery_pct: null })]));
  await table();
  expect(screen.getByText("FII and DII: no data")).toBeVisible();
  expect(screen.getByRole("button", { name: "Delivery over 60%" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "AAA" }).closest("tr")).toHaveTextContent("No data");
});
