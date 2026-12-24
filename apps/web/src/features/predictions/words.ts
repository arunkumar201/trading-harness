import type { AnalysisEvent, Signal, Trend } from "@/api/http/analysis-shapes";
import type { ForecastModel } from "@/api/types";

const REASONS: Record<string, string> = {
  low_liquidity: "traded too little",
  return_too_small_after_costs: "return too small after costs",
  direction_unclear: "direction unclear",
  loss_risk_too_high: "chance of a loss too high",
  missing_numbers: "a number is missing",
};

export const reasonText = (reason: string): string =>
  REASONS[reason] ?? reason.replaceAll("_", " ");

/** 30 return too small after costs, 4 direction unclear */
export const leftOutText = (leftOut: Record<string, number>): string =>
  Object.entries(leftOut)
    .sort(([, a], [, b]) => b - a)
    .map(([reason, count]) => `${count} ${reasonText(reason)}`)
    .join(", ");

export const STAGE_WORDS: Record<ForecastModel["stage"], string> = {
  active: "In use",
  shadow: "On trial",
  candidate: "Not in use",
  retired: "Retired",
};

/** The service calls these buy and sell. They read past prices, so they must not sound like advice. */
export const SIGNAL_WORDS: Record<Signal, string> = {
  strong_buy: "Strong up reading",
  buy: "Up reading",
  wait: "No clear reading",
  sell: "Down reading",
  strong_sell: "Strong down reading",
};

export const TREND_WORDS: Record<Trend, string> = {
  strong_up: "Strong up",
  up: "Up",
  weak_up: "Weak up",
  sideways: "Sideways",
  weak_down: "Weak down",
  down: "Down",
  strong_down: "Strong down",
};

export const trendWay = (trend: Trend): "up" | "down" | null =>
  trend.endsWith("up") ? "up" : trend.endsWith("down") ? "down" : null;

/** A chance this close to half leans to neither side. */
const NO_LEAN = 0.02;

export function disagrees(probability: number, trend: Trend): boolean {
  const way = trendWay(trend);
  const lean = probability - 0.5;
  return (lean > NO_LEAN && way === "down") || (lean < -NO_LEAN && way === "up");
}

/** "INFY moved from strong buy to wait at 1500.00." in the words that this view uses. */
export function eventText({ kind, message }: AnalysisEvent): string {
  if (kind !== "signal_changed") return message;
  return message.replace(/\b(?:strong )?(?:buy|sell)\b|\bwait\b/g, (said) =>
    SIGNAL_WORDS[said.replace(" ", "_") as Signal].toLowerCase(),
  );
}
