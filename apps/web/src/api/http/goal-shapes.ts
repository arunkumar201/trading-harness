import type { Goal, GoalList, GoalReport, GoalRun } from "../types";
import { toolCalls } from "./chat-shapes";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

const run = {
  id: text,
  scheduled: flag,
  status: oneOf(["waiting", "running", "done", "failed"] as const),
  error: nullable(text),
  created_at: text,
  finished_at: nullable(text),
};
const goalRun = object<GoalRun>(run);

export const goalRuns = object<{ runs: GoalRun[] }>({ runs: list(goalRun) });
export const goalReport = object<GoalReport>({ ...run, report: text, tool_calls: toolCalls });

export const goalList = object<GoalList>({
  goals: list(
    object<Goal>({
      id: text,
      text,
      at: text,
      weekday: nullable(number),
      ends_on: text,
      created_at: text,
      state: oneOf(["active", "paused", "ended"] as const),
      next_run_at: nullable(text),
      newest_run: nullable(goalRun),
    }),
  ),
  most_active: number,
});
