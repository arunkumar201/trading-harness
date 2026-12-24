import type { Meter } from "@/api/types";
import { formatQuantity } from "@/lib/format";

export const METER_NAME: Record<Meter, string> = {
  seats: "People with an account",
  alerts: "Active alerts",
  assistant_messages: "Assistant messages",
  research_runs: "Research runs",
  backtests: "Backtests",
};

export const METERS = [
  "seats",
  "assistant_messages",
  "research_runs",
  "backtests",
  "alerts",
] as const satisfies readonly Meter[];

const MONTHLY: ReadonlySet<Meter> = new Set(["assistant_messages", "research_runs", "backtests"]);

/** "2,000 a month", as a plan promises it. */
export const allowance = (meter: Meter, limit: number | null): string =>
  limit === null ? "No limit" : `${formatQuantity(limit)}${MONTHLY.has(meter) ? " a month" : ""}`;
