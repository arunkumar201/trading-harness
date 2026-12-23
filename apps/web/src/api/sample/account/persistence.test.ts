import { expect, it } from "vitest";

import { booksTotal, testApi, testClock, ticket, TUESDAY } from "../testing";
import { STARTING_CASH } from "./state";

const KEY = "harness.sample.account";
const DAY = 86_400_000;
const refuse = () => {
  throw new DOMException("full", "QuotaExceededError");
};
const open = (now = () => TUESDAY) => testApi({ storage: localStorage, now });

it("opens with three settled positions, their orders and balanced books", async () => {
  const account = await testApi().getAccount();
  expect(account.positions).toHaveLength(3);
  for (const { quantity, sellable_quantity } of account.positions) {
    expect(sellable_quantity).toBe(quantity);
  }
  expect(account.orders).toHaveLength(3);
  expect(account.orders.every(({ status }) => status === "COMPLETE")).toBe(true);
  expect(account.orders.every(({ placed_at }) => placed_at < "2026-12-22")).toBe(true);
  expect(booksTotal(account)).toBe(STARTING_CASH);
  expect(account).toMatchObject({ starting_cash: "1000000.00", synthetic: true });
});

it("lets a first visitor sell, but not shares they just bought", async () => {
  const api = testApi();
  const [held] = (await api.getAccount()).positions;
  const sale = { symbol: held?.symbol ?? "", side: "SELL", quantity: 5 } as const;
  expect((await api.placeOrder(ticket(sale))).status).toBe("COMPLETE");
  await api.placeOrder(ticket({ symbol: "LT", quantity: 2 }));
  const refused = await api.placeOrder(ticket({ symbol: "LT", side: "SELL", quantity: 1 }));
  expect(refused.status).toBe("REJECTED");
  expect(booksTotal(await api.getAccount())).toBe(STARTING_CASH);
});

it("keeps the NSE and BSE shares of a company apart", async () => {
  const api = testApi();
  await api.placeOrder(ticket({ symbol: "SBIN", quantity: 4 }));
  await api.placeOrder(ticket({ symbol: "BSE:SBIN", quantity: 3 }));
  const { positions } = await api.getAccount();
  expect(positions.slice(-2)).toMatchObject([
    { symbol: "SBIN", quantity: 4 },
    { symbol: "BSE:SBIN", quantity: 3 },
  ]);
  const refused = await api.placeOrder(ticket({ symbol: "BSE:TCS", side: "SELL", quantity: 1 }));
  expect(refused.reason).toMatch(/You hold no TCS BSE/);
});

it("comes back after a reload with the same account and sensible prices", async () => {
  const api = open();
  await api.placeOrder(ticket());
  await api.placeOrder(ticket({ order_type: "LIMIT", price: "500", symbol: "TCS" }));
  const before = await api.getAccount();
  const after = await open().getAccount();
  expect(after.cash).toBe(before.cash);
  expect(after.orders).toEqual(before.orders);
  after.positions.forEach((position, i) => {
    const last = Number(before.positions[i]?.last_price);
    expect(Math.abs(Number(position.last_price) / last - 1)).toBeLessThan(0.01);
  });
});

it("lets go of today's shares in the next session", async () => {
  await open().placeOrder(ticket({ quantity: 3 }));
  const quantity = async (now: number) =>
    (await open(() => now).getAccount()).positions.find(({ symbol }) => symbol === "RELIANCE")
      ?.sellable_quantity;
  expect(await quantity(TUESDAY)).toBe(0);
  expect(await quantity(TUESDAY + DAY)).toBe(3);
});

it.each([
  ["broken JSON", "{oops"],
  ["another version", JSON.stringify({ version: 99, value: {} })],
  ["half an account", JSON.stringify({ version: 1, value: { cash: 5, holdings: [] } })],
])("starts again from %s", async (_, saved) => {
  localStorage.setItem(KEY, saved);
  expect(booksTotal(await open().getAccount())).toBe(STARTING_CASH);
});

it("starts again when saved numbers do not add up", async () => {
  await open().getAccount();
  const saved = JSON.parse(localStorage.getItem(KEY) ?? "");
  saved.value.cash += 100;
  localStorage.setItem(KEY, JSON.stringify(saved));
  expect(booksTotal(await open().getAccount())).toBe(STARTING_CASH);
});

it("works when the browser refuses to store anything", async () => {
  const storage = { getItem: refuse, setItem: refuse } as unknown as Storage;
  const api = testApi({ storage });
  expect((await api.placeOrder(ticket())).status).toBe("COMPLETE");
});

it("fills a waiting order as the live market moves", async () => {
  const clock = testClock();
  const api = testApi({ now: clock.now });
  const { rows } = await api.getScreener();
  const last = rows.find(({ symbol }) => symbol === "SBIN")?.last ?? 0;
  const price = Math.round((last - 0.5) * 20) / 20;
  const { id, status } = await api.placeOrder(
    ticket({ symbol: "SBIN", order_type: "LIMIT", price: String(price) }),
  );
  expect(status).toBe("OPEN");
  let found;
  for (let i = 0; i < 5000 && found?.status !== "COMPLETE"; i++) {
    clock.forward(5000);
    found = (await api.getAccount()).orders.find((order) => order.id === id);
  }
  expect(found?.status).toBe("COMPLETE");
  expect(Number(found?.average_price)).toBeLessThanOrEqual(price);
});
