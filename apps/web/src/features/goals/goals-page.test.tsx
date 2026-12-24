import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { Goal, GoalReport, GoalRun } from "@/api/types";
import { ScheduleView } from "@/features/chat/cards/work";
import { renderPanel, signedInAs } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { GoalsPage } from ".";

const run = (id: string, more: Partial<GoalRun> = {}): GoalRun => ({
  id,
  scheduled: true,
  status: "done",
  error: null,
  created_at: "2026-12-22T12:30:00Z",
  finished_at: "2026-12-22T12:31:00Z",
  ...more,
});
const goal = (id: string, more: Partial<Goal> = {}): Goal => ({
  id,
  text: "Check my watchlist",
  at: "18:00",
  weekdays: [],
  ends_on: "2027-01-31",
  created_at: "2026-12-21T09:00:00Z",
  state: "active",
  next_run_at: "2026-12-23T12:30:00Z",
  newest_run: null,
  ...more,
});
const report = (one: GoalRun, more: Partial<GoalReport> = {}): GoalReport => ({
  ...one,
  report: "**ZELQORA** rose.",
  tool_calls: [],
  ...more,
});

function open(address: string, methods: Partial<HarnessApi>) {
  history.replaceState(null, "", address);
  return renderPanel(<GoalsPage />, {
    ...signedInAs("trader"),
    listGoals: async () => ({ goals: [goal("g1")], most_active: 5 }),
    listGoalRuns: async () => [],
    ...methods,
  });
}
const query = (name: string) => new URLSearchParams(location.search).get(name);
const button = (name: string | RegExp) => screen.findByRole("button", { name });

beforeEach(() => history.replaceState(null, "", "/"));

it("saves a goal and opens it", async () => {
  const createGoal = vi.fn<HarnessApi["createGoal"]>(async () => ({
    goals: [goal("g1")],
    most_active: 5,
  }));
  const { user } = open("/?view=goals", { createGoal });
  await user.type(await screen.findByLabelText("What should it look at?"), "Check my watchlist");
  await user.click(screen.getByRole("button", { name: "Friday" }));
  await user.click(screen.getByRole("button", { name: "Wednesday" }));
  await user.click(await button("Save goal"));
  await waitFor(() => expect(query("goal")).toBe("g1"));
  expect(createGoal.mock.calls[0]?.[0]).toMatchObject({
    text: "Check my watchlist",
    at: "18:00",
    weekdays: [2, 4],
  });
  expect(await screen.findByText(/^No report yet/)).toBeVisible();
});

it("says why a goal was not saved, and keeps what was typed", async () => {
  const { user } = open("/?view=goals", {
    createGoal: async () => {
      throw new ApiError("conflict", "Pause or delete a goal first.", 409);
    },
  });
  const field = await screen.findByLabelText("What should it look at?");
  await user.type(field, "Check the news");
  await user.click(await button("Save goal"));
  expect(await screen.findByRole("alert")).toHaveTextContent("Pause or delete a goal first.");
  expect(field).toHaveValue("Check the news");
});

it("reads the newest report, and an older one from the list or the address", async () => {
  const [first, second] = [run("r1", { created_at: "2026-12-21T12:30:00Z" }), run("r2")];
  const { user } = open("/?view=goals&goal=g1", {
    listGoalRuns: async () => [second, first],
    getGoalReport: async (_, id) =>
      id === "r2" ? report(second) : report(first, { report: "Quiet." }),
  });
  expect(await screen.findByText("ZELQORA")).toBeVisible();
  const reports = within(screen.getByRole("navigation", { name: "Reports" }));
  await user.click(reports.getByRole("button", { name: /21 Dec/ }));
  expect(await screen.findByText("Quiet.")).toBeVisible();
  expect(query("report")).toBe("r1");
});

it("puts a suggestion on a card that waits for a press", async () => {
  usePreferences.setState({ watchlist: ["TCS"] });
  const proposal = { kind: "watchlist", action: "add", symbols: ["INFY"] };
  const { user } = open("/?view=goals&goal=g1", {
    listGoalRuns: async () => [run("r1")],
    getGoalReport: async () =>
      report(run("r1"), {
        tool_calls: [
          {
            call_id: "goal-card",
            name: "propose_watchlist_change",
            arguments: {},
            ok: true,
            error: null,
            result: {
              summary: "Suggested.",
              data: { proposal },
              source: "Your request",
              as_of: null,
              synthetic: false,
            },
          },
        ],
      }),
  });
  const add = await button("Add to watchlist");
  expect(usePreferences.getState().watchlist).toEqual(["TCS"]);
  await user.click(add);
  expect(usePreferences.getState().watchlist).toContain("INFY");
});

it("runs now, and says why a run failed", async () => {
  const failed = run("r1", { status: "failed", scheduled: false, error: "It took too long." });
  let runs = [failed];
  const runGoal = vi.fn<HarnessApi["runGoal"]>(async () => {
    runs = [run("r2", { status: "waiting", scheduled: false }), failed];
    return runs;
  });
  const { user } = open("/?view=goals&goal=g1", {
    runGoal,
    listGoalRuns: async () => runs,
    getGoalReport: async () => report(failed, { report: "" }),
  });
  expect(await screen.findByText("It took too long.")).toBeVisible();
  await user.click(await button("Run now"));
  expect(await screen.findByText(/waits for its turn/)).toBeVisible();
  expect(runGoal).toHaveBeenCalledExactlyOnceWith("g1");
  expect(await button("Run now")).toBeDisabled();
});

it("pauses, takes up again and deletes after a question", async () => {
  let state: Goal["state"] = "active";
  const list = async () => ({ goals: [goal("g1", { state })], most_active: 5 });
  const pauseGoal = vi.fn<HarnessApi["pauseGoal"]>((_, paused) => {
    state = paused ? "paused" : "active";
    return list();
  });
  const deleteGoal = vi.fn<HarnessApi["deleteGoal"]>(list);
  const { user } = open("/?view=goals&goal=g1", { listGoals: list, pauseGoal, deleteGoal });
  await user.click(await button("Pause"));
  await user.click(await button("Take up again"));
  expect(pauseGoal.mock.calls).toEqual([
    ["g1", true],
    ["g1", false],
  ]);
  await user.click(await button("Delete"));
  expect(deleteGoal).not.toHaveBeenCalled();
  await user.click(await button("Delete goal"));
  await waitFor(() => expect(query("goal")).toBeNull());
  expect(deleteGoal).toHaveBeenCalledExactlyOnceWith("g1");
});

it("asks nothing more about a goal that it deleted", async () => {
  let goals = [goal("g1"), goal("g2")];
  const asked: string[] = [];
  const { user } = open("/?view=goals&goal=g1", {
    listGoals: async () => ({ goals, most_active: 5 }),
    listGoalRuns: async (id) => {
      if (!goals.some((one) => one.id === id)) asked.push(id);
      return [];
    },
    deleteGoal: async (id) => {
      goals = goals.filter((one) => one.id !== id);
      return { goals, most_active: 5 };
    },
  });
  await user.click(await button("Delete"));
  await user.click(await button("Delete goal"));
  await waitFor(() => expect(query("goal")).toBeNull());
  expect(await screen.findByLabelText("What should it look at?")).toBeVisible();
  expect(asked).toEqual([]);
});

it("lets a viewer read and change nothing", async () => {
  const { user } = open("/?view=goals&goal=g1", signedInAs("viewer"));
  expect(await screen.findByRole("heading", { name: "Check my watchlist" })).toBeVisible();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Run now" })).toBeNull());
  await user.click(await button("New goal"));
  expect(await screen.findByText(/^Setting a goal needs a trader/)).toBeVisible();
});

it("says so when the goal of a link is gone, and goes back", async () => {
  const { user } = open("/?view=goals&goal=nobody", {});
  expect(await screen.findByText("This goal is no longer here")).toBeVisible();
  await user.click(await button("Workspace"));
  await waitFor(() => expect(location.search).toBe(""));
});

it("edits a goal in place, starting from what it says now", async () => {
  const updateGoal = vi.fn<HarnessApi["updateGoal"]>(async () => ({
    goals: [goal("g1")],
    most_active: 5,
  }));
  const { user } = open("/?view=goals&goal=g1", { updateGoal });
  await user.click(await button("Edit"));
  expect(screen.getByLabelText("What should it look at?")).toHaveValue("Check my watchlist");
  await user.click(screen.getByRole("button", { name: "Weekdays" }));
  await user.click(screen.getByRole("button", { name: /Before open/ }));
  await user.click(await button("Save goal"));

  await waitFor(() => expect(updateGoal).toHaveBeenCalled());
  expect(updateGoal.mock.calls[0]).toMatchObject([
    "g1",
    { at: "08:30", weekdays: [0, 1, 2, 3, 4] },
  ]);
});

it("saves a schedule from the chat only when the person presses", async () => {
  const createGoal = vi.fn<HarnessApi["createGoal"]>(async () => ({ goals: [], most_active: 5 }));
  const { user } = renderPanel(
    <ScheduleView id="call-1" proposal={{ text: "Check it", at: "18:00", weekdays: [4] }} />,
    { ...signedInAs("trader"), createGoal },
  );
  expect(await screen.findByText("Every Friday at 18:00 IST")).toBeVisible();
  expect(createGoal).not.toHaveBeenCalled();

  await user.click(await button("Save schedule"));

  expect(createGoal.mock.calls[0]?.[0]).toMatchObject({ text: "Check it", weekdays: [4] });
  expect(await screen.findByText("Saved. Find it under Schedules.")).toBeVisible();
});
