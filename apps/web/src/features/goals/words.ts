import type { Goal, GoalRun } from "@/api/types";

export const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
] as const;

export const STATES: Record<Goal["state"], string> = {
  active: "Active",
  paused: "Paused",
  ended: "Ended",
};

export const RUN_STATES: Record<GoalRun["status"], string> = {
  waiting: "Waiting",
  running: "Being written",
  done: "Done",
  failed: "Failed",
};

/** "Every day at 18:00 IST" */
export const scheduleText = ({ at, weekday }: Pick<Goal, "at" | "weekday">): string =>
  `Every ${weekday === null ? "day" : (WEEKDAYS[weekday] ?? "week")} at ${at} IST`;
