import type { Meter } from "@/api/types";
import { formatQuantity } from "@/lib/format";

export const METER_NAME: Record<Meter, string> = {
  seats: "People with an account",
  alerts: "Active alerts",
  assistant_messages: "Assistant messages",
  research_runs: "Research runs",
  backtests: "Backtests",
  ai_cost: "AI budget",
};

export const METERS = [
  "seats",
  "assistant_messages",
  "research_runs",
  "backtests",
  "ai_cost",
  "alerts",
] as const satisfies readonly Meter[];

const MONTHLY: ReadonlySet<Meter> = new Set([
  "assistant_messages",
  "research_runs",
  "backtests",
  "ai_cost",
]);

/** The backend counts what the AI model costs in millionths of a US dollar. */
export const USD = 1_000_000;
const DOLLARS = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

/** "2,000", or "$5.00" for the AI budget. */
export const amountOf = (meter: Meter, count: number): string =>
  meter === "ai_cost" ? DOLLARS.format(count / USD) : formatQuantity(count);

/** "2,000 a month", as a plan promises it. */
export const allowance = (meter: Meter, limit: number | null): string =>
  limit === null ? "No limit" : `${amountOf(meter, limit)}${MONTHLY.has(meter) ? " a month" : ""}`;
