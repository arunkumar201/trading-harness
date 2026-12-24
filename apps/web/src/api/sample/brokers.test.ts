import { expect, it } from "vitest";

import { testApi, testClock, TUESDAY } from "./testing";

const HOUR = 3_600_000;

it("connects a practice broker until 06:00 in India, and asks for a login the next day", async () => {
  const { now, forward } = testClock();
  const api = testApi({ now, storage: localStorage });
  const stateOf = async (id: string) =>
    (await api.listBrokers()).find((one) => one.id === id)?.state;
  expect((await api.listBrokers()).map(({ id }) => id)[0]).toBe("practice");
  await expect(api.getBrokerPortfolio("practice")).rejects.toMatchObject({ status: 409 });

  const { state, login_url } = await api.connectBroker("practice");
  expect(login_url).toBeNull();
  expect(await stateOf("practice")).toBe("waiting");
  const [india] = await api.finishBrokerLogin("practice", { state, code: "practice" });
  expect(india).toMatchObject({ state: "connected", expires_at: "2026-12-23T00:30:00.000Z" });
  const again = api.finishBrokerLogin("practice", { state, code: "practice" });
  await expect(again).rejects.toMatchObject({ status: 409 });

  const { holdings, cash } = await api.getBrokerPortfolio("practice");
  expect(holdings).toHaveLength(5);
  for (const { currency, quantity, average_price, last_price, value, profit } of holdings) {
    expect(currency).toBe("INR");
    expect(Number(value)).toBeCloseTo(Number(last_price) * Number(quantity), 2);
    const gain = (Number(last_price) - Number(average_price)) * Number(quantity);
    expect(Number(profit)).toBeCloseTo(gain, 2);
  }
  expect(cash).toEqual([{ currency: "INR", amount: "25000.00" }]);

  forward(24 * HOUR);
  expect(await stateOf("practice")).toBe("login_needed");
  await expect(api.getBrokerPortfolio("practice")).rejects.toMatchObject({ status: 409 });
  // Still there on the next visit.
  const later = testApi({ now, storage: localStorage });
  expect((await later.disconnectBroker("practice"))[0]?.state).toBe("not_connected");
});

it("gives up a login that nobody finished in ten minutes", async () => {
  const { now, forward } = testClock();
  const api = testApi({ now });
  const { state } = await api.connectBroker("practice-global");
  forward(10 * 60_000);
  const late = api.finishBrokerLogin("practice-global", { state, code: "practice" });
  await expect(late).rejects.toMatchObject({ status: 409 });
  expect((await api.listBrokers())[1]?.state).toBe("not_connected");
});

it("makes and removes keys, and keeps none of their secrets", async () => {
  const api = testApi({ now: () => TUESDAY, storage: localStorage });
  const { key, id } = await api.createMcpKey("Laptop");
  expect(JSON.stringify({ ...localStorage })).not.toContain(key);
  expect((await api.listMcpKeys()).keys).toMatchObject([{ name: "Laptop", last_used_at: null }]);
  for (let i = 1; i < 10; i++) await api.createMcpKey(`Key ${i}`);
  await expect(api.createMcpKey("One more")).rejects.toMatchObject({ status: 409 });
  expect((await api.removeMcpKey(id)).keys).toHaveLength(9);
});
