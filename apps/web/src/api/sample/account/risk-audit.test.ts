import { expect, it } from "vitest";

import type { HarnessApi } from "../../client";
import { testApi, ticket } from "../testing";

const limits = async (api: HarnessApi) =>
  Object.fromEntries((await api.getRisk()).limits.map((limit) => [limit.name, limit]));
const actions = async (api: HarnessApi) =>
  (await api.getAudit(null)).entries.map(({ action }) => action);

it("counts holdings and waiting buys against the limits, as the checks do", async () => {
  const api = testApi();
  const held = (await api.getAccount()).positions.length;
  expect((await limits(api))["max_open_positions"]).toMatchObject({
    used: String(held),
    limit: "10",
    used_pct: held * 10,
  });
  const price = (await api.getBars("RELIANCE", "1d")).bars.at(-1)?.close ?? 0;
  const waiting = ticket({ order_type: "LIMIT", price: String(Math.floor(price * 0.9)) });
  expect((await api.placeOrder(waiting)).status).toBe("OPEN");
  expect((await limits(api))["max_open_positions"]?.used).toBe(String(held + 1));
  expect((await limits(api))["max_order_value"]).toMatchObject({ used: null, used_pct: null });
});

it("names the largest stock and how much of the account it is", async () => {
  const api = testApi();
  const { positions, equity } = await api.getAccount();
  const top = positions.toSorted((a, b) => Number(b.market_value) - Number(a.market_value))[0];
  const largest = (await limits(api))["max_position_pct"];
  expect(largest?.subject).toBe(top?.symbol);
  expect(Number(largest?.used)).toBeCloseTo((Number(top?.market_value) / Number(equity)) * 100, 1);
});

it("shows a stop in the risk view and in the log, with the reason", async () => {
  const api = testApi();
  await api.setKillSwitch(true, "Lunch");
  expect(await api.getRisk()).toMatchObject({
    trading_state: "HALTED",
    trading_state_reason: "Lunch",
  });
  const refused = await api.placeOrder(ticket());
  const { entries } = await api.getAudit(null);
  expect(entries.slice(0, 2)).toMatchObject([
    { seq: 2, action: "order.place", reason: refused.reason, orders: [{ id: refused.id }] },
    { seq: 1, action: "trading.halted", reason: "Lunch", actor: "local" },
  ]);
  await api.setKillSwitch(false, "Back");
  expect((await actions(api))[0]).toBe("trading.active");
});

it("gives the log in pages that join up", async () => {
  const api = testApi();
  for (let i = 0; i < 103; i++) await api.placeOrder(ticket({ quantity: 0 }));
  const first = await api.getAudit(null);
  expect(first.entries).toHaveLength(100);
  const rest = await api.getAudit(first.next);
  expect(rest.entries.map(({ seq }) => seq)).toEqual([3, 2, 1]);
  expect(rest.next).toBeNull();
});

it("keeps the log for the next visit", async () => {
  await testApi({ storage: localStorage }).placeOrder(ticket());
  expect(await actions(testApi({ storage: localStorage }))).toEqual(["order.place"]);
});
