import { act, fireEvent, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { Listing, ListingSearch } from "@/api/types";
import { INDIA, useDisplay } from "@/lib/display";
import { renderPanel } from "@/test/render";
import { CommandPalette } from "@/workspace/command-palette";
import { closePalette } from "@/workspace/palette-store";
import { usePreferences } from "@/workspace/preferences";

import { AddSymbol } from "./add-symbol";

const listing = (symbol: string, name: string, extra: Partial<Listing> = {}): Listing => ({
  symbol,
  name,
  exchange: symbol.startsWith("BSE:") ? "BSE" : "NSE",
  isin: null,
  scrip_code: null,
  status: "listed",
  has_prices: true,
  last_price_date: null,
  ...extra,
});

const answer = (results: Listing[], synthetic = false, count = 3): ListingSearch => ({
  results,
  directory: { source: null, as_of: null, count, synthetic },
});

// In the server's order, which no ranking of the browser's own would give.
const RESULTS = [
  listing("ZED", "Orbit Zed Limited", { has_prices: false }),
  listing("ORBIT", "Orbit Limited"),
  listing("BSE:GONE", "Orbit Gone Limited", { status: "delisted", has_prices: false }),
];

/** Answers after the debounce and then some, as a server does. */
const late = (result: ListingSearch) =>
  vi.fn(
    (_query: string, _options?: { signal?: AbortSignal }) =>
      new Promise<ListingSearch>((resolve) => setTimeout(() => resolve(result), 50)),
  );

beforeEach(() => {
  useDisplay.setState(INDIA);
  usePreferences.setState(usePreferences.getInitialState(), true);
  closePalette();
});

async function openPalette(searchListings: ReturnType<typeof late>) {
  const view = renderPanel(<CommandPalette onSignedOut={() => {}} />, { searchListings });
  await view.user.keyboard("{Control>}k{/Control}");
  await screen.findByRole("dialog", { name: "Search or run" });
  return view;
}

/** Each value at once, so no load on the machine can put a pause between two letters. */
const enter = (...values: string[]) => {
  for (const value of values) {
    fireEvent.change(screen.getByRole("combobox"), { target: { value } });
  }
};

const stocks = async () =>
  within(await screen.findByRole("group", { name: "Stocks" })).getAllByRole("option");

it("shows only what the server returns, in its order, and Enter takes the first", async () => {
  const searchListings = late(answer(RESULTS));
  const { user } = await openPalette(searchListings);
  expect(screen.queryByRole("group", { name: "Stocks" })).toBeNull();
  enter("o", "or", "orb", "orbi", "orbit");
  expect((await stocks()).map((option) => option.textContent)).toEqual([
    "ZED NSEOrbit Zed Limitedno price",
    "ORBIT NSEOrbit Limited",
    "GONE BSEOrbit Gone Limiteddelistedno price",
  ]);
  // One request for the word, not one for each letter.
  expect(searchListings.mock.calls.map(([query]) => query)).toEqual(["orbit"]);
  await screen.findByRole("option", { name: /^ZED/, selected: true });
  await user.keyboard("{Enter}");
  expect(usePreferences.getState().symbol).toBe("ZED");
});

it("puts a share's listing on the person's first market before its other one", async () => {
  await openPalette(
    late(answer([listing("ZED", "Zed"), listing("TCS", "Tata"), listing("BSE:TCS", "Tata")])),
  );
  enter("t");
  expect((await stocks()).map((option) => option.textContent)).toEqual([
    "ZED NSEZed",
    "TCS NSETata",
    "TCS BSETata",
  ]);
  act(() => useDisplay.setState({ market: "BSE" }));
  expect((await stocks()).map((option) => option.textContent)).toEqual([
    "ZED NSEZed",
    "TCS BSETata",
    "TCS NSETata",
  ]);
});

it("cancels the request for words that were typed over", async () => {
  const searchListings = vi.fn(
    (_query: string, _options?: { signal?: AbortSignal }) => new Promise<ListingSearch>(() => {}),
  );
  await openPalette(searchListings);
  enter("orb");
  await vi.waitFor(() => expect(searchListings).toHaveBeenCalledTimes(1));
  enter("orbit");
  await vi.waitFor(() => expect(searchListings).toHaveBeenCalledTimes(2));
  expect(searchListings.mock.calls[0]?.[1]?.signal?.aborted).toBe(true);
});

it("has no price note on made-up companies", async () => {
  const { user } = await openPalette(late(answer(RESULTS.slice(0, 1), true)));
  await user.keyboard("zed");
  expect((await stocks()).map((option) => option.textContent)).toEqual([
    "ZED NSEOrbit Zed Limited",
  ]);
});

it("says how to sync an empty list", async () => {
  const { user } = await openPalette(late(answer([], false, 0)));
  await user.keyboard("orbit");
  expect(await screen.findByRole("status")).toHaveTextContent(
    "The list of shares is not synced yet. Run python -m harness_api.listings sync.",
  );
});

it("marks a stock without a price in the add box, and adds the first on Enter", async () => {
  const onPick = vi.fn();
  const { user } = renderPanel(
    <AddSymbol watchlist={[]} inputRef={{ current: null }} onPick={onPick} />,
    { searchListings: late(answer(RESULTS)) },
  );
  await user.type(screen.getByRole("combobox"), "orbit");
  expect(await screen.findByRole("option", { name: /^ZED/ })).toHaveTextContent("no price");
  expect(screen.getByRole("option", { name: /^ORBIT/ })).not.toHaveTextContent("no price");
  await user.keyboard("{Enter}");
  expect(onPick).toHaveBeenCalledWith("ZED");
});
