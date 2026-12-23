import { formatPercent } from "@/lib/format";

/**
 * The service puts its warnings in front of the summary: "SAMPLE DATA: … EXPERIMENTAL MODEL: … text".
 * This cuts off the text, which the panel shows as figures. When the text isn't found the whole
 * summary counts as the warning, so a warning can never get lost.
 */
export function warningIn(summary: string, text: string): string {
  const start = text ? summary.indexOf(text) : -1;
  return (start < 0 ? summary : summary.slice(0, start)).trim();
}

const REASONS: Record<string, string> = {
  low_liquidity: "traded too little",
  return_too_small_after_costs: "return too small after costs",
  direction_unclear: "direction unclear",
  loss_risk_too_high: "chance of a loss too high",
  model_not_approved: "model has not passed its checks",
};

/** 30 return too small after costs, 4 direction unclear */
export const rejectedText = (rejected: Record<string, number>): string =>
  Object.entries(rejected)
    .sort(([, a], [, b]) => b - a)
    .map(([reason, count]) => `${count} ${REASONS[reason] ?? reason.replaceAll("_", " ")}`)
    .join(", ");

/** `prob_target_beats_base_rate` is "prob target beats base rate". */
export const checkName = (name: string): string => name.replaceAll("_", " ");

/** A fraction as a signed return: 0.012 is +1.20% */
export const formatReturn = (fraction: number): string => formatPercent(fraction * 100);

/** A fraction as a chance or a cost: 0.56 is 56.00% */
export const formatShare = (fraction: number): string =>
  formatPercent(fraction * 100, { signed: false });

/** The sentence of a ranking's note that says one list is kept back, or null. An empty list alone can't tell. */
export const withheldText = (note: string, side: "bullish" | "bearish"): string | null =>
  note.match(new RegExp(`The ${side} list is not shown[^.]*\\.`))?.[0] ?? null;
