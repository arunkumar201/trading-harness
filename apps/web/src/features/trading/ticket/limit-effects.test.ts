import { expect, it } from "vitest";

import type { LimitUse } from "@/api/types";
import { makeAccount } from "@/test/render";

import { makeOrder, makePosition } from "../test-data";
import { limitEffects } from "./limit-effects";

const gross: LimitUse = {
  name: "max_gross_exposure_pct",
  unit: "percent",
  limit: "80",
  used: "0",
  used_pct: 0,
  subject: null,
};
const account = makeAccount({
  cash: "90000.00",
  positions: [makePosition({ symbol: "TCS", quantity: 100, last_price: "100" })],
  orders: [
    makeOrder({ symbol: "INFY", quantity: 100, price: "50" }),
    makeOrder({ id: "2", symbol: "TCS", side: "SELL", quantity: 5 }),
  ],
});
const noPrice = () => null;
const lines = (...args: Parameters<typeof limitEffects>) =>
  limitEffects(...args).map(({ name, before, after, limit, over }) =>
    [name, before, after, limit, over ? "over" : ""].join(" | "),
  );

it("counts holdings and waiting buys, before and after a buy", () => {
  const order = { symbol: "TCS", side: "BUY", quantity: 160 } as const;
  expect(lines(order, account, { limits: [gross] }, 100, noPrice)).toEqual([
    "Value of this order |  | ₹16,000.00 | ₹2,00,000.00 | ",
    "TCS, of equity | 10.00% | 26.00% | 25% | over",
    "All stocks, of equity | 15.00% | 31.00% | 80% | ",
    "Stocks held | 2 | 2 | 10 | ",
  ]);
});

it("is at a limit without being over it", () => {
  const order = { symbol: "TCS", side: "BUY", quantity: 150 } as const;
  expect(limitEffects(order, account, undefined, 100, noPrice)[1]).toMatchObject({
    after: "25.00%",
    over: false,
  });
});

it("counts a new stock, and says when that is one too many", () => {
  const full = { ...account, limits: { ...account.limits, max_open_positions: 2 } };
  const order = { symbol: "ITC", side: "BUY", quantity: 1 } as const;
  expect(limitEffects(order, full, undefined, 100, noPrice).at(-1)).toEqual({
    name: "Stocks held",
    before: "2",
    after: "3",
    limit: "2",
    over: true,
  });
});

it("a sell makes everything smaller, at the live price", () => {
  const order = { symbol: "TCS", side: "SELL", quantity: 100 } as const;
  const effects = lines(order, account, undefined, 200, (name) => (name === "TCS" ? 200 : null));
  // Equity is ₹90,000 and 100 shares at ₹200.
  expect(effects.slice(1)).toEqual([
    "TCS, of equity | 18.18% | 0.00% | 25% | ",
    "Stocks held | 2 | 1 | 10 | ",
  ]);
});

it("warns of an order that is too large for one order, also a sell", () => {
  const order = { symbol: "TCS", side: "SELL", quantity: 100 } as const;
  expect(limitEffects(order, account, undefined, 2000.01, noPrice)[0]?.over).toBe(true);
});
