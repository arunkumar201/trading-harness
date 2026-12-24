import { beforeEach, expect, it } from "vitest";

import type { OrderTicket } from "../../types";
import { JsonStore } from "../storage";
import { booksTotal, ticket } from "../testing";
import { PaperAccount } from "./paper-account";
import { isAccountState, STARTING_CASH, type AccountState } from "./state";

const START = STARTING_CASH;

let prices: Map<string, number>;
let session: number;
let clock: number;
let account: PaperAccount;

const market = {
  get session() {
    return session;
  },
  has: (symbol: string) => prices.has(symbol),
  last: (symbol: string) => (prices.get(symbol) ?? 0) * 100,
  previousClose: () => 100_000,
  days: [],
  closeOn: () => 100_000,
};

function trade(symbol: string, rupees: number): void {
  prices.set(symbol, rupees);
  account.onPrices();
}

const order = (changes: Partial<OrderTicket> = {}) =>
  account.place(ticket({ symbol: "AAA", ...changes }));
const now = (id: string) => account.snapshot().orders.find((item) => item.id === id);

beforeEach(() => {
  session = 100;
  clock = 0;
  prices = new Map(Array.from("ABCDEFGHIJKL", (letter) => [letter.repeat(3), 1000]));
  account = new PaperAccount(market, new JsonStore(null, "k", 1, isAccountState), () => clock, {
    seed: 1,
    cash: STARTING_CASH,
    realised: 0,
    charges: 0,
    holdings: [],
    orders: [],
    nextOrder: 1,
    kill: { engaged: false, reason: null },
    dayStart: { session: 100, equity: STARTING_CASH },
  } satisfies AccountState);
});

it("fills a market order at once, 5 bps worse, with delivery charges", () => {
  const done = order({ quantity: 100 });
  expect(done).toMatchObject({
    status: "COMPLETE",
    filled_quantity: 100,
    average_price: "1000.50",
  });
  // On ₹1,00,050: STT 100.05, exchange 3.07, SEBI 0.10, stamp duty 15.01, GST 0.57.
  expect(done.charges).toBe("118.80");
  expect(account.snapshot().cash).toBe("899831.20");
});

it("rounds slippage against the trader", () => {
  prices.set("AAA", 100.05);
  expect(order().average_price).toBe("100.15");
  session += 1;
  expect(order({ side: "SELL" }).average_price).toBe("99.95");
});

it("makes a buy limit wait and never pays more than the limit", () => {
  const { id, status } = order({ order_type: "LIMIT", price: "990" });
  expect(status).toBe("OPEN");
  trade("AAA", 990.05);
  expect(now(id)?.status).toBe("OPEN");
  trade("AAA", 990);
  expect(now(id)).toMatchObject({ status: "COMPLETE", average_price: "990.00" });
  expect(order({ order_type: "LIMIT", price: "1100" })).toMatchObject({ average_price: "990.50" });
});

it("says when an order filled, not only when it was placed", () => {
  const { id, filled_at } = order({ order_type: "LIMIT", price: "990" });
  expect(filled_at).toBeNull();
  clock = 60_000;
  trade("AAA", 990);
  expect(now(id)).toMatchObject({
    placed_at: "1970-01-01T00:00:00.000Z",
    filled_at: "1970-01-01T00:01:00.000Z",
  });
});

it("takes only sells after a change to that, and everything after a change back", () => {
  order({ quantity: 10 });
  session += 1;
  const buy = order({ order_type: "LIMIT", price: "990" });
  const sell = order({ side: "SELL", quantity: 2, order_type: "LIMIT", price: "1010" });
  expect(account.setTradingState("REDUCING", "Careful")).toMatchObject({
    trading_state: "REDUCING",
    trading_state_reason: "Careful",
    kill_switch: { engaged: false },
  });
  expect(now(buy.id)).toMatchObject({
    status: "CANCELLED",
    reason: expect.stringContaining("only sells"),
  });
  expect(now(sell.id)?.status).toBe("OPEN");
  expect(order()).toMatchObject({
    status: "REJECTED",
    reason: expect.stringContaining("Only sells are allowed"),
  });
  expect(order({ side: "SELL", quantity: 1 }).status).toBe("COMPLETE");
  expect(account.setKillSwitch(false, "Back").trading_state).toBe("ACTIVE");
  expect(order().status).toBe("COMPLETE");
});

it("can go from a stop to only sells, and back to a stop", () => {
  account.setKillSwitch(true, "Lunch");
  expect(account.setTradingState("REDUCING", "Back in part").trading_state).toBe("REDUCING");
  expect(account.setTradingState("HALTED", "Lunch").trading_state_reason).toBe("Lunch");
  expect(account.setTradingState("ACTIVE", "Back").trading_state).toBe("ACTIVE");
});

it("gives the orders in pages that join up", () => {
  for (let i = 0; i < 205; i++) order({ quantity: 0 });
  const ids: string[] = [];
  let cursor: string | null = null;
  do {
    const page = account.orders(cursor);
    ids.push(...page.orders.map(({ id }) => id));
    cursor = page.next_cursor;
  } while (cursor !== null);
  expect(ids).toEqual(Array.from({ length: 205 }, (_, i) => `S-${205 - i}`));
  expect(() => account.orders("S-999")).toThrow(/no such cursor/);
});

it("never sells under a sell limit", () => {
  order();
  session += 1;
  const { id } = order({ side: "SELL", order_type: "LIMIT", price: "1010" });
  trade("AAA", 1009.95);
  expect(now(id)?.status).toBe("OPEN");
  trade("AAA", 1010);
  expect(now(id)).toMatchObject({ status: "COMPLETE", average_price: "1010.00" });
});

it("turns SL-M into a market order at the trigger, and SL into a limit order", () => {
  const market = order({ order_type: "SL-M", trigger_price: "1010" });
  const limit = order({ order_type: "SL", trigger_price: "1010", price: "1011" });
  trade("AAA", 1005);
  expect(now(market.id)?.status).toBe("OPEN");
  trade("AAA", 1020);
  expect(now(market.id)).toMatchObject({ status: "COMPLETE", average_price: "1020.55" });
  expect(now(limit.id)?.status).toBe("OPEN");
  trade("AAA", 1008);
  expect(now(limit.id)).toMatchObject({ status: "COMPLETE", average_price: "1008.55" });
});

it("blocks selling what is not held, or was bought today", () => {
  expect(order({ side: "SELL" }).reason).toMatch(/You hold no AAA/);
  order();
  expect(account.snapshot().positions[0]?.sellable_quantity).toBe(0);
  expect(order({ side: "SELL" }).reason).toMatch(/settle in the next session/);
  session += 1;
  expect(account.snapshot().positions[0]?.sellable_quantity).toBe(10);
  expect(order({ side: "SELL", quantity: 11 }).reason).toMatch(/can't sell 11/);
  expect(order({ side: "SELL" }).status).toBe("COMPLETE");
  expect(account.snapshot().positions).toEqual([]);
});

it("does not promise the same shares or the same cash twice", () => {
  order();
  session += 1;
  const waiting = { side: "SELL", order_type: "LIMIT", price: "1500" } as const;
  const first = order({ ...waiting, quantity: 7 });
  expect(order({ ...waiting, quantity: 4 }).status).toBe("REJECTED");
  account.cancel(first.id);
  expect(order({ ...waiting, quantity: 4 }).status).toBe("OPEN");

  for (const symbol of ["BBB", "CCC", "DDD", "EEE", "FFF"]) {
    expect(order({ symbol, order_type: "LIMIT", price: "900", quantity: 215 }).status).toBe("OPEN");
  }
  expect(order({ symbol: "GGG", quantity: 100 }).reason).toMatch(/free/);
});

it.each([
  [{ quantity: 0 }, /whole number/],
  [{ quantity: 1.5 }, /whole number/],
  [{ quantity: -3 }, /whole number/],
  [{ quantity: Number.NaN }, /whole number/],
  [{ symbol: "NOPE" }, /not in the sample market/],
  [{ order_type: "LIMIT" }, /needs a price/],
  [{ order_type: "LIMIT", price: "100.03" }, /steps of ₹0.05/],
  [{ order_type: "LIMIT", price: "Infinity" }, /more than zero/],
  [{ price: "100" }, /can't have a limit price/],
  [{ order_type: "SL-M" }, /needs a trigger/],
  [{ order_type: "SL-M", trigger_price: "990" }, /must be above/],
  [{ order_type: "SL", trigger_price: "1010", price: "1005" }, /can't be below/],
  [{ quantity: 200 }, /limit for one order is ₹2,00,000/],
] satisfies [Partial<OrderTicket>, RegExp][])("refuses %o with a reason", (changes, reason) => {
  const refused = order(changes);
  expect(refused.status).toBe("REJECTED");
  expect(refused.reason).toMatch(reason);
  expect(account.snapshot()).toMatchObject({ cash: "1000000.00", positions: [] });
});

it("limits one position to 25% of the account and counts waiting buys", () => {
  order({ quantity: 150 });
  expect(order({ order_type: "LIMIT", price: "900", quantity: 100 }).status).toBe("OPEN");
  expect(order({ quantity: 20 }).reason).toMatch(/more than 25%/);
});

it("limits the number of positions to ten", () => {
  for (const symbol of [...prices.keys()].slice(0, 10)) order({ symbol });
  expect(order({ symbol: "KKK" }).reason).toMatch(/10 positions/);
  expect(order({ symbol: "AAA" }).status).toBe("COMPLETE");
});

it("gives back the first order when an id is sent again", () => {
  const same = ticket({ symbol: "AAA" });
  const first = account.place(same);
  expect(account.place({ ...same, quantity: 99 })).toEqual(first);
  expect(account.snapshot().orders).toHaveLength(1);
});

it("cancels waiting orders and blocks new ones while the kill switch is on", () => {
  const waiting = order({ order_type: "LIMIT", price: "900" });
  expect(account.setKillSwitch(true, "Lunch").kill_switch).toEqual({
    engaged: true,
    reason: "Lunch",
  });
  expect(now(waiting.id)?.status).toBe("CANCELLED");
  expect(order().reason).toMatch(/kill switch/);
  trade("AAA", 800);
  expect(now(waiting.id)?.status).toBe("CANCELLED");
  account.setKillSwitch(false, "");
  expect(order().status).toBe("COMPLETE");
});

it("turns the kill switch on when the day's loss reaches ₹30,000", () => {
  order({ quantity: 190 });
  const waiting = order({ symbol: "BBB", order_type: "LIMIT", price: "900" });
  trade("AAA", 850);
  expect(account.snapshot().kill_switch.engaged).toBe(false);
  trade("AAA", 840);
  expect(account.snapshot().kill_switch.reason).toMatch(/30,000/);
  expect(now(waiting.id)?.status).toBe("CANCELLED");
  expect(account.setKillSwitch(false, "").kill_switch.engaged).toBe(true);
});

it("cancels only what is waiting", () => {
  const done = order();
  expect(() => account.cancel(done.id)).toThrow(/no longer waiting/);
  expect(() => account.cancel("S-99")).toThrow(/no order/);
});

it("keeps the books balanced to the paisa through random trading", () => {
  let roll = 12_345;
  const next = (below: number) => (roll = (roll * 48_271) % 2_147_483_647) % below;
  const symbols = [...prices.keys()].slice(0, 6);
  let filled = 0;
  for (let i = 0; i < 600; i++) {
    const symbol = symbols[next(symbols.length)] ?? "AAA";
    trade(symbol, 960 + next(1600) / 20);
    const side = next(2) ? "BUY" : "SELL";
    const price = 960 + next(1600) / 20;
    const limit = next(2) ? { order_type: "LIMIT" as const, price: String(price) } : {};
    if (order({ symbol, side, quantity: 1 + next(60), ...limit }).status === "COMPLETE") filled++;
    if (i % 20 === 0) session += 1;
    const snapshot = account.snapshot();
    expect(booksTotal(snapshot)).toBe(START);
    expect(Number(snapshot.cash)).toBeGreaterThanOrEqual(0);
    const { realised_pnl, unrealised_pnl, charges_paid } = snapshot;
    const gains = Number(realised_pnl) + Number(unrealised_pnl) - Number(charges_paid);
    expect(Number(snapshot.equity)).toBeCloseTo(1_000_000 + gains, 2);
  }
  expect(filled).toBeGreaterThan(100);
});

it("changes a waiting order after the same checks as a new one", () => {
  const { id } = order({ order_type: "LIMIT", price: "990", quantity: 10 });
  expect(account.modify(id, { quantity: 200, price: "985" })).toMatchObject({
    id,
    status: "OPEN",
    quantity: 200,
    price: "985.00",
  });
  expect(() => account.modify(id, { quantity: 250 })).toThrow(
    /limit for one order.*waits as it was/,
  );
  expect(now(id)).toMatchObject({ quantity: 200, price: "985.00" });
  trade("AAA", 985);
  expect(now(id)?.status).toBe("COMPLETE");
  expect(() => account.modify(id, { quantity: 5 })).toThrow(/no longer waiting/);
});
