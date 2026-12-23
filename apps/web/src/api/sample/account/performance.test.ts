import { expect, it } from "vitest";

import { testApi, testClock, ticket, TUESDAY } from "../testing";

const DAY = 86_400_000;
const open = (now: number) => testApi({ storage: localStorage, now: () => now });
const KEY = "harness.sample.account";

it("starts at the opening cash, ends at the account's equity and explains what is missing", async () => {
  const api = testApi();
  const performance = await api.getPerformance();
  const { points } = performance;
  expect(performance).toMatchObject({ sessions: 8, as_of: "2026-12-22", synthetic: true });
  expect(points.map(({ date }) => date)).toEqual([
    "2026-12-11",
    "2026-12-14",
    "2026-12-15",
    "2026-12-16",
    "2026-12-17",
    "2026-12-18",
    "2026-12-21",
    "2026-12-22",
  ]);
  expect(points[0]).toMatchObject({ equity: "1000000.00", benchmark: 100 });
  const { equity } = await api.getAccount();
  expect(points.at(-1)?.equity).toBe(equity);
  expect(performance.total_return.value).toBeCloseTo(Number(equity) / 1_000_000 - 1, 10);
  expect(performance.max_drawdown.value).toBeLessThanOrEqual(0);
  expect(performance.volatility).toEqual({
    value: null,
    reason: "Needs 21 sessions, and there are 8.",
  });
});

it("adds every session that passed, never changes a past one, and then has the risk", async () => {
  const clock = testClock();
  const storage = localStorage;
  const first = testApi({ now: clock.now, storage });
  await first.placeOrder(ticket());
  const before = await first.getPerformance();
  // Away for four weeks, on another visit.
  clock.forward(28 * DAY);
  const after = await testApi({ now: clock.now, storage }).getPerformance();
  expect(after.sessions).toBe(28);
  expect(after.points.slice(0, 7).map(({ equity }) => equity)).toEqual(
    before.points.slice(0, 7).map(({ equity }) => equity),
  );
  expect(after.volatility.value).toBeGreaterThan(0);
  expect(after.sharpe.value).not.toBeNull();
});

it("opens an account that an older version saved, without a curve for its past", async () => {
  await testApi({ storage: localStorage }).getAccount();
  const saved = JSON.parse(localStorage.getItem(KEY) ?? "");
  delete saved.value.closes;
  localStorage.setItem(KEY, JSON.stringify(saved));
  const old = await open(TUESDAY).getPerformance();
  expect(old.sessions).toBe(1);
  expect(old.total_return.reason).toBe("Needs 2 sessions, and there is 1.");
  expect((await open(TUESDAY + DAY).getPerformance()).sessions).toBe(2);
});
