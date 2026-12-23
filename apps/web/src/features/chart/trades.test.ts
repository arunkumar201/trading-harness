import { describe, expect, it } from "vitest";

import { makeAccount } from "@/test/render";

import { day, ist, makeBar, makeOrder } from "./fixtures";
import { barForTrade, paperActivity, tradeMarkers } from "./trades";

describe("paperActivity", () => {
  it("has finished orders as trades and waiting ones as price levels", () => {
    const account = makeAccount({
      positions: [
        {
          symbol: "TCS",
          quantity: 10,
          average_price: "99.5",
          last_price: "100",
          market_value: "1000",
          unrealised_pnl: "5",
          sellable_quantity: 0,
        },
      ],
      orders: [
        makeOrder({ id: "a" }),
        makeOrder({ id: "b", status: "REJECTED" }),
        makeOrder({ id: "c", symbol: "INFY" }),
        makeOrder({
          id: "d",
          side: "SELL",
          status: "PARTIAL",
          filled_quantity: 4,
          order_type: "SL",
          price: "90",
          trigger_price: "91",
        }),
      ],
    });
    const { trades, levels } = paperActivity(account, "TCS");
    expect(trades).toHaveLength(1);
    expect(levels.map(({ title, price }) => [title, price])).toEqual([
      ["Avg 10", 99.5],
      ["Sell 6 limit", 90],
      ["Sell 6 trigger", 91],
    ]);
  });
});

describe("barForTrade", () => {
  const bars = [
    makeBar(ist("2026-12-21T15:25"), 100),
    makeBar(ist("2026-12-22T09:15"), 100),
    makeBar(ist("2026-12-22T09:20"), 100),
  ];

  it("finds the bar that contains the order", () => {
    expect(barForTrade("2026-12-22T09:19:59+05:30", bars, "5m")).toBe(bars[1]?.time);
  });

  it("moves an order from after hours to the next bar", () => {
    expect(barForTrade("2026-12-21T20:00:00+05:30", bars, "5m")).toBe(bars[1]?.time);
  });

  it("has no bar for orders outside the chart or without a real date", () => {
    expect(barForTrade("2026-12-20T10:00:00+05:30", bars, "5m")).toBeNull();
    expect(barForTrade("2026-12-22T09:25:00+05:30", bars, "5m")).toBeNull();
    expect(barForTrade("soon", bars, "5m")).toBeNull();
  });

  it("uses the day in India for daily bars", () => {
    const daily = [makeBar(day("2026-12-21"), 100), makeBar(day("2026-12-22"), 100)];
    expect(barForTrade("2026-12-21T19:00:00Z", daily, "1d")).toBe(day("2026-12-22"));
  });
});

const trade = (side: "BUY" | "SELL", quantity: number, date: string) => ({
  side,
  quantity,
  placedAt: `${date}T10:00:00+05:30`,
});

it("tradeMarkers adds up each side of a bar, oldest first", () => {
  const bars = [makeBar(day("2026-12-21"), 100), makeBar(day("2026-12-22"), 100)];
  const trades = [
    trade("SELL", 1500, "2026-12-22"),
    trade("BUY", 5, "2026-12-21"),
    trade("BUY", 7, "2026-12-21"),
  ];
  expect(tradeMarkers(trades, bars, "1d")).toEqual([
    { time: day("2026-12-21"), side: "BUY", text: "B 12" },
    { time: day("2026-12-22"), side: "SELL", text: "S 1,500" },
  ]);
});
