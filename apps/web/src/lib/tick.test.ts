import { describe, expect, it } from "vitest";

import { isOnTick, nearestPrice, tickSize } from "./tick";

describe("tick size", () => {
  it.each([
    [100, 0.01],
    [249.99, 0.01],
    [250, 0.05],
    [1000, 0.05],
    [1210, 0.1],
    [8300, 0.5],
    [12_000, 1],
    [25_000, 5],
  ])("on NSE ₹%d moves in steps of ₹%d", (price, step) => {
    expect(tickSize(price, "NSE")).toBe(step);
  });

  it("has its own bands on BSE, and a common step when no price is known", () => {
    expect([tickSize(99, "BSE"), tickSize(1210, "BSE")]).toEqual([0.01, 0.05]);
    expect(tickSize(null, "NSE")).toBe(0.05);
  });

  it("is a cent in the US, whatever the price and the account's step in rupees", () => {
    expect([tickSize(12_000, "NYSE"), tickSize(null, "NASDAQ", 0.05)]).toEqual([0.01, 0.01]);
  });

  it("tells and finds prices on a step", () => {
    expect([isOnTick(1210.05, 0.1), isOnTick(1210.1, 0.1)]).toEqual([false, true]);
    expect(nearestPrice(1210.04, 0.1)).toBe(1210);
    expect(nearestPrice(0, 0.05)).toBe(0.05);
  });
});
