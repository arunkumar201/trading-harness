import type { Quote } from "@/api/types";
import { formatInr, formatPercent } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { selectChangePct } from "@/live/hooks";

export const CONDITIONS = ["price_above", "price_below", "change_above", "change_below"] as const;
export type Condition = (typeof CONDITIONS)[number];

export interface AlertRule {
  symbol: string;
  condition: Condition;
  /** Rupees for a price, percent for a day change. */
  level: number;
}

export const CONDITION_LABEL: Record<Condition, string> = {
  price_above: "Price goes above",
  price_below: "Price goes below",
  change_above: "Day change goes above",
  change_below: "Day change goes below",
};

export const isPriceCondition = (condition: Condition): boolean => condition.startsWith("price");

/**
 * The number a rule looks at, or null when the quote can't tell. A day change counts as it is shown,
 * with two decimals, so +0.78% is never "above 0.78%".
 */
export function measure(condition: Condition, quote: Quote | undefined): number | null {
  if (!quote) return null;
  if (isPriceCondition(condition)) return quote.last;
  const change = selectChangePct(quote);
  return change === null ? null : Number(change.toFixed(2));
}

/**
 * True when the price is past the level. An alert can't be set while this is true, so the first
 * quote that makes it true is the one that crossed.
 */
export function isMet({ condition, level }: AlertRule, quote: Quote | undefined): boolean {
  const value = measure(condition, quote);
  if (value === null) return false;
  return condition.endsWith("above") ? value > level : value < level;
}

export function formatLevel(condition: Condition, value: number): string {
  return isPriceCondition(condition) ? formatInr(value) : formatPercent(value);
}

/** Price goes above ₹1,300.00 */
export function ruleText({ condition, level }: AlertRule): string {
  return `${CONDITION_LABEL[condition]} ${formatLevel(condition, level)}`;
}

/** RELIANCE went above ₹1,300.00 */
export function firedText({ symbol, condition, level }: AlertRule): string {
  const what = isPriceCondition(condition) ? "" : " day change";
  const way = condition.endsWith("above") ? "above" : "below";
  return `${labelOf(symbol)}${what} went ${way} ${formatLevel(condition, level)}`;
}

export function parseLevel(condition: Condition, text: string): number | null {
  const plain = text.trim().replaceAll(",", "").replace(/%$/, "");
  if (!/^[+-]?(\d{1,9}(\.\d*)?|\.\d+)$/.test(plain)) return null;
  const value = Number(plain);
  return isPriceCondition(condition) && value <= 0 ? null : value;
}

/** Why a rule can't start waiting now, or null when it can. */
export function whyNotNow(rule: AlertRule, quote: Quote | undefined): string | null {
  const now = measure(rule.condition, quote);
  if (now === null)
    return `There is no live price for ${labelOf(rule.symbol)} yet. Try again in a moment.`;
  if (!isMet(rule, quote)) return null;
  const what = isPriceCondition(rule.condition) ? "price" : "day change";
  return `This is already true: the ${what} is ${formatLevel(rule.condition, now)} now. Choose another level.`;
}
