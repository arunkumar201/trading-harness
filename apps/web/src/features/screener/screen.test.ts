import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import type { ScreenerRow } from "@/api/types";

import {
  filterItems,
  NO_FILTERS,
  PRESETS,
  sortItems,
  toItem,
  togglePreset,
  type Filters,
  type Sort,
} from "./screen";

const item = (symbol: string, extra: Partial<ScreenerRow> = {}) =>
  toItem({
    symbol,
    name: `${symbol} Limited`,
    sector: "IT",
    last: 100,
    change_pct: 1,
    volume: 1,
    volume_ratio: 1,
    delivery_pct: 50,
    rsi_14: 50,
    sma_50: 80,
    high_52w: 125,
    low_52w: 50,
    ...extra,
  });
const symbols = (items: { symbol: string }[]) => items.map(({ symbol }) => symbol);

describe("toItem", () => {
  it("works out the distance from the average and from the high", () => {
    expect(item("A")).toMatchObject({ vs_sma_50: 25, below_high: 20 });
  });

  it("has no distance without an average, and none below zero at a new high", () => {
    expect(item("A", { sma_50: null }).vs_sma_50).toBeNull();
    expect(item("A", { high_52w: 90 }).below_high).toBe(0);
    expect(item("A", { high_52w: 0 }).below_high).toBeNull();
  });
});

describe("filterItems", () => {
  const items = [
    item("UP", { change_pct: 2, rsi_14: 71 }),
    item("DOWN", { change_pct: -2, rsi_14: 29, sector: "Bank" }),
    item("FLAT", { change_pct: 0, rsi_14: null, sma_50: null, high_52w: 105 }),
  ];
  const withPreset = (...presets: Parameters<typeof togglePreset>[1][]) =>
    symbols(filterItems(items, { ...NO_FILTERS, presets }));

  it("applies each preset", () => {
    expect(withPreset("gainers")).toEqual(["UP"]);
    expect(withPreset("losers")).toEqual(["DOWN"]);
    expect(withPreset("oversold")).toEqual(["DOWN"]);
    expect(withPreset("overbought")).toEqual(["UP"]);
    expect(withPreset("above_sma")).toEqual(["UP", "DOWN"]);
    expect(withPreset("near_high")).toEqual(["FLAT"]);
  });

  it("needs every filter to match", () => {
    expect(withPreset("above_sma", "losers")).toEqual(["DOWN"]);
    expect(symbols(filterItems(items, { ...NO_FILTERS, sector: "Bank", text: " down " }))).toEqual([
      "DOWN",
    ]);
  });
});

it("starts with NSE, so no company is there twice, and searches tickers only", () => {
  const items = ["INFY", "BSE:INFY", "BSE:TCS"].map((symbol) => item(symbol, { name: "Any" }));
  const on = (exchange: Filters["exchange"], text = "") =>
    symbols(filterItems(items, { ...NO_FILTERS, exchange, text }));
  expect(symbols(filterItems(items, NO_FILTERS))).toEqual(["INFY"]);
  expect(on("BSE")).toEqual(["BSE:INFY", "BSE:TCS"]);
  expect(on(null)).toEqual(["INFY", "BSE:INFY", "BSE:TCS"]);
  expect(on(null, "bse:")).toEqual([]);
});

describe("sortItems", () => {
  it("puts the two listings of a company next to each other, NSE first", () => {
    const items = [item("BSE:B"), item("BSE:A"), item("B"), item("A")];
    expect(symbols(sortItems(items, { key: "symbol", descending: false }))).toEqual([
      "A",
      "BSE:A",
      "B",
      "BSE:B",
    ]);
  });

  it("keeps rows with no value last in both directions", () => {
    const items = [
      item("NONE", { rsi_14: null }),
      item("HIGH", { rsi_14: 80 }),
      item("LOW", { rsi_14: 20 }),
    ];
    expect(symbols(sortItems(items, { key: "rsi_14", descending: true }))).toEqual([
      "HIGH",
      "LOW",
      "NONE",
    ]);
    expect(symbols(sortItems(items, { key: "rsi_14", descending: false }))).toEqual([
      "LOW",
      "HIGH",
      "NONE",
    ]);
  });
});

it("turns off the opposite preset", () => {
  expect(togglePreset(["gainers", "above_sma"], "losers")).toEqual(["above_sma", "losers"]);
  expect(togglePreset(["losers"], "losers")).toEqual([]);
});

interface Case {
  filters: Pick<Filters, "text" | "sector" | "presets">;
  sort: Sort;
  symbols: string[];
}
// The chat's filters read the same file, in packages/harness/tests/test_screener.py.
const shared = JSON.parse(
  readFileSync("../../packages/harness/tests/screen_cases.json", "utf8"),
) as { rows: ScreenerRow[]; cases: Case[] };

it.each(shared.cases)(
  "finds what the chat finds for $filters",
  ({ filters, sort, symbols: found }) => {
    const items = filterItems(shared.rows.map(toItem), { ...filters, exchange: "NSE" });
    expect(symbols(sortItems(items, sort))).toEqual(found);
    const [first] = filters.presets;
    if (first) expect(PRESETS.find(({ id }) => id === first)?.sort).toEqual(sort);
  },
);
