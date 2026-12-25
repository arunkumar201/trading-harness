import { expect, it } from "vitest";

import type { HarnessApi } from "../client";
import type { NewGoal } from "../types";
import { testApi, testClock } from "./testing";

const HOUR = 3_600_000;
const goal = (more: Partial<NewGoal> = {}): NewGoal => ({
  text: "Tell me how the market did",
  at: "18:00",
  weekdays: [],
  ends_on: "2026-12-31",
  ...more,
});

async function make(api: HarnessApi, more: Partial<NewGoal> = {}) {
  const made = (await api.createGoal(goal(more))).goals.at(-1);
  if (!made) throw new Error("no goal");
  return made;
}

it("runs once a day by the clock, when somebody looks", async () => {
  const clock = testClock(); // 11:00 in India, on a Tuesday
  const api = testApi({ now: clock.now });
  const { id, next_run_at } = await make(api);
  expect(next_run_at).toBe("2026-12-22T12:30:00.000Z");
  expect(await api.listGoalRuns(id)).toEqual([]);
  clock.forward(8 * HOUR);
  await api.listGoals();
  const { goals } = await api.listGoals();
  expect(goals[0]?.next_run_at).toBe("2026-12-23T12:30:00.000Z");
  expect(await api.listGoalRuns(id)).toMatchObject([{ scheduled: true, status: "done" }]);
});

it("keeps to its weekday, its pause and its last day", async () => {
  const clock = testClock();
  const api = testApi({ now: clock.now });
  const wednesday = await make(api, { weekdays: [2] });
  expect(wednesday.next_run_at).toBe("2026-12-23T12:30:00.000Z");
  const paused = await make(api);
  await api.pauseGoal(paused.id, true);
  const today = await make(api, { ends_on: "2026-12-22" });
  clock.forward(24 * HOUR);
  const { goals } = await api.listGoals();
  expect(goals.map(({ state }) => state)).toEqual(["active", "paused", "ended"]);
  clock.forward(8 * HOUR);
  await api.listGoals();
  expect(await api.listGoalRuns(wednesday.id)).toHaveLength(1);
  expect(await api.listGoalRuns(paused.id)).toHaveLength(0);
  await expect(api.runGoal(today.id)).rejects.toMatchObject({ status: 409 });
});

it("only reads and suggests, whatever the goal says", async () => {
  const api = testApi();
  const order = await make(api, { text: "buy 10 RELIANCE" });
  const [run] = await api.runGoal(order.id);
  const report = await api.getGoalReport(order.id, run?.id ?? "");
  expect(report.tool_calls.map(({ name }) => name)).toEqual([
    "get_market_overview",
    "get_paper_account",
  ]);
  const alert = await make(api, { text: "Alert me when RELIANCE is above 5000" });
  const [second] = await api.runGoal(alert.id);
  const names = (await api.getGoalReport(alert.id, second?.id ?? "")).tool_calls;
  expect(names.at(-1)?.name).toBe("propose_alert");
  await expect(api.createGoal(goal({ text: "/buy RELIANCE 5" }))).rejects.toMatchObject({
    status: 422,
  });
});

it("has room for five at once, and forgets a deleted one", async () => {
  const api = testApi();
  for (let n = 0; n < 4; n += 1) await make(api);
  const last = await make(api);
  await expect(api.createGoal(goal())).rejects.toMatchObject({ status: 409 });
  expect((await api.deleteGoal(last.id)).goals).toHaveLength(4);
  await expect(api.listGoalRuns(last.id)).rejects.toMatchObject({ status: 404 });
  await expect(api.createGoal(goal({ ends_on: "2027-03-23" }))).rejects.toMatchObject({
    status: 422,
  });
});

it("changes a goal, and keeps to its new days", async () => {
  const clock = testClock(); // a Tuesday
  const api = testApi({ now: clock.now });
  const { id } = await make(api);
  const { goals } = await api.updateGoal(id, goal({ at: "09:00", weekdays: [4, 3] }));
  expect(goals[0]).toMatchObject({
    weekdays: [3, 4],
    next_run_at: "2026-12-24T03:30:00.000Z",
  });
});
