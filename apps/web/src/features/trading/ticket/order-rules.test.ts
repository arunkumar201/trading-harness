import { describe, expect, it } from "vitest";

import { makeAccount } from "@/test/render";

import { makeOrder, makePosition } from "../test-data";
import { draftFrom, toTickText, withType, type Draft } from "./draft";
import { freeCash, heldCash, maxBuyQuantity, validate } from "./order-rules";

const draft = (extra: Partial<Draft>): Draft => ({ ...draftFrom(null), ...extra });
const check = (extra: Partial<Draft>, account = makeAccount(), last: number | null = 100) =>
  validate("RELIANCE", draft(extra), account, last);

const sell = (quantity: string, position?: Parameters<typeof makePosition>[0]) =>
  check(
    { side: "SELL", quantity },
    makeAccount({ positions: position ? [makePosition(position)] : [] }),
  ).quantity;

const priceOf = (symbol: string) => (symbol === "TCS" ? 200 : 100);

const most = (extra: Parameters<typeof makeAccount>[0]) =>
  maxBuyQuantity(makeAccount(extra), "RELIANCE", 100);

describe("quantity", () => {
  it.each(["", "0", "-1", "1.5", "ten"])("refuses %j", (quantity) => {
    expect(check({ quantity }).quantity).toMatch(/whole number/);
  });

  it("allows Indian grouping", () => {
    expect(check({ quantity: "1,000" })).toEqual({});
  });
});

describe("prices", () => {
  it("needs a price for LIMIT, both for SL, a trigger for SL-M and none for MARKET", () => {
    expect(Object.keys(check({ type: "MARKET" }))).toEqual([]);
    expect(Object.keys(check({ type: "LIMIT" }))).toEqual(["price"]);
    expect(Object.keys(check({ type: "SL" })).sort()).toEqual(["price", "trigger"]);
    expect(Object.keys(check({ type: "SL-M" }))).toEqual(["trigger"]);
  });

  it.each([
    [100, "100.03", "100.031", "0.01"],
    [500, "500.05", "500.01", "0.05"],
    [1210, "1210.10", "1210.05", "0.10"],
  ])("near ₹%d takes %s but not %s, in steps of ₹%s", (last, on, off, step) => {
    expect(check({ type: "LIMIT", price: on }, makeAccount(), last).price).toBeUndefined();
    expect(check({ type: "LIMIT", price: off }, makeAccount(), last).price).toBe(
      `Prices move in steps of ₹${step}.`,
    );
  });

  it("never offers or takes a finer step than the account's own", () => {
    const base = makeAccount();
    const account = { ...base, limits: { ...base.limits, tick_size: "0.05" } };
    expect(check({ type: "LIMIT", price: "65.86" }, account, 65.85).price).toBe(
      "Prices move in steps of ₹0.05.",
    );
    expect(check({ type: "LIMIT", price: "65.90" }, account, 65.85).price).toBeUndefined();
    expect(withType(draft({}), "LIMIT", 65.86, "NSE", 0.05).price).toBe("65.85");
  });

  it("wants the SL limit at or past the trigger, on the side of the order", () => {
    const account = makeAccount({ positions: [makePosition()] });
    const sl = (side: Draft["side"], price: string) =>
      check({ side, type: "SL", trigger: "100", price }, account).price;
    expect(sl("BUY", "99.95")).toMatch(/or higher/);
    expect(sl("BUY", "100")).toBeUndefined();
    expect(sl("SELL", "100.05")).toMatch(/or lower/);
    expect(sl("SELL", "100")).toBeUndefined();
  });
});

describe("selling", () => {
  it("has no short selling", () => {
    expect(sell("1")).toMatch(/You hold no RELIANCE/);
    expect(sell("11", {})).toMatch(/You hold 10/);
    expect(sell("10", {})).toBeUndefined();
  });

  it("explains T+1", () => {
    expect(sell("1", { sellable_quantity: 0 })).toMatch(/bought these shares today.*T\+1/);
    expect(sell("5", { sellable_quantity: 4 })).toMatch(/can sell 4 today/);
    expect(sell("4", { sellable_quantity: 4 })).toBeUndefined();
  });

  it("says so when a waiting sell order already covers the shares", () => {
    const orders = [
      makeOrder({ side: "SELL", quantity: 6 }),
      makeOrder({ side: "SELL", quantity: 9, status: "CANCELLED" }),
    ];
    const why = (sellable_quantity: number) =>
      check(
        { side: "SELL", quantity: "5" },
        makeAccount({ positions: [makePosition({ sellable_quantity })], orders }),
      ).quantity;
    expect(why(4)).toBe("You can sell 4 now. 6 are in waiting sell orders.");
    expect(why(1)).toBe(
      "You can sell 1 now. 6 are in waiting sell orders. 3 were bought today (T+1).",
    );
  });
});

describe("money", () => {
  it("keeps to the limit for one order", () => {
    expect(check({ quantity: "2000" })).toEqual({});
    expect(check({ quantity: "2001" }).quantity).toMatch(/limit for one order is ₹2,00,000\.00/);
  });

  it("needs enough cash, less what waiting buy orders hold", () => {
    const account = makeAccount({
      cash: "10000",
      orders: [
        makeOrder({ quantity: 50, price: "100" }),
        makeOrder({ quantity: 50, price: "100", status: "CANCELLED" }),
        makeOrder({ quantity: 50, price: "100", side: "SELL" }),
      ],
    });
    expect(heldCash(account)).toBe(5_000);
    expect(freeCash(account)).toBe(5_000);
    expect(check({ quantity: "50" }, account)).toEqual({});
    expect(check({ quantity: "51" }, account).quantity).toMatch(/You have ₹5,000\.00 free/);
  });

  it("counts waiting market orders at the price now", () => {
    const orders = [makeOrder({ symbol: "TCS", quantity: 30, order_type: "MARKET", price: null })];
    const account = makeAccount({ cash: "10000", orders });
    expect(freeCash(account, priceOf)).toBe(4_000);
    expect(maxBuyQuantity(account, "RELIANCE", 100, priceOf)).toBe(39);
    expect(validate("RELIANCE", draft({ quantity: "41" }), account, 100, priceOf).quantity).toMatch(
      /You have ₹4,000\.00 free/,
    );
  });

  it("leaves the check to the backend while there is no price", () => {
    expect(check({ quantity: "999999" }, makeAccount(), null)).toEqual({});
  });

  it("works out the most to buy from cash, the order limit and the position limit", () => {
    expect(most({})).toBe(1990);
    expect(most({ cash: "1000" })).toBe(9);
    expect(most({ positions: [makePosition({ quantity: 2_400 })] })).toBe(99);
    expect(most({ positions: [makePosition({ quantity: 9_000 })] })).toBe(0);
    // A waiting buy of ₹1,00,000 leaves ₹1,50,000 of the ₹2,50,000 allowed in one symbol.
    expect(most({ orders: [makeOrder({ quantity: 1_000, price: "100" })] })).toBe(1492);
  });
});

describe("filling in prices", () => {
  it("rounds to a valid step", () => {
    expect(toTickText(2847.33)).toBe("2847.30");
    expect(toTickText(847.33)).toBe("847.35");
    expect(toTickText(101.023, "BSE")).toBe("101.00");
    expect(toTickText(null)).toBe("");
  });

  it("fills a price when its field appears and keeps it after that", () => {
    const limit = withType(draft({}), "LIMIT", 101.02);
    expect(limit.price).toBe("101.02");
    const stop = withType({ ...limit, price: "90" }, "SL", 110);
    expect(stop).toMatchObject({ price: "90", trigger: "110.00" });
  });
});
