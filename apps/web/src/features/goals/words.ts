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

/** Monday to Friday. */
export const WORKDAYS: readonly number[] = [0, 1, 2, 3, 4];

/** "Every day at 18:00 IST", "Every Monday and Friday at 09:00 IST" */
export const scheduleText = ({ at, weekdays }: Pick<Goal, "at" | "weekdays">): string => {
  const names = weekdays.map((day) => WEEKDAYS[day]);
  const days = !names.length
    ? "day"
    : String(weekdays) === String(WORKDAYS)
      ? "weekday"
      : new Intl.ListFormat("en-GB").format(names.filter((name) => name !== undefined));
  return `Every ${days} at ${at} IST`;
};
