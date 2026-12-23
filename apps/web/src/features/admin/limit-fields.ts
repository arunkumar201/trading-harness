import type { LimitSet } from "@/api/types";
import { LIMIT_NAMES } from "@/lib/limit-names";

export type LimitField = Exclude<keyof LimitSet, "version" | "instrument_rules">;
export type LimitTexts = Record<LimitField, string>;

interface Rule {
  /** Rupees go to the backend as text, so that no digit is lost. */
  unit: "₹" | "%" | "";
  min: number;
  max?: number;
}

const PERCENT: Rule = { unit: "%", min: 0, max: 100 };
const COUNT: Rule = { unit: "", min: 1 };

/** What the backend accepts, to say it early. The backend checks it all again. */
const RULES: Record<LimitField, Rule> = {
  max_daily_loss: { unit: "₹", min: 0.01 },
  max_drawdown_pct: PERCENT,
  max_order_value: { unit: "₹", min: 0.01 },
  max_quantity: COUNT,
  max_position_pct: PERCENT,
  max_sector_pct: PERCENT,
  max_gross_exposure_pct: PERCENT,
  max_open_positions: COUNT,
  price_collar_pct: PERCENT,
  circuit_band_pct: PERCENT,
  tick_size: { unit: "₹", min: 0.01 },
  max_orders_per_second: { unit: "", min: 1, max: 9 },
  max_auto_fills_per_strategy: COUNT,
  max_price_age_sessions: { unit: "", min: 0 },
};

export const LIMIT_FIELDS = Object.keys(RULES) as LimitField[];

export const limitLabel = (field: LimitField): string => {
  const { unit } = RULES[field];
  return `${LIMIT_NAMES[field] ?? field}${unit && `, ${unit}`}`;
};

export const limitTexts = (limits: LimitSet): LimitTexts =>
  Object.fromEntries(LIMIT_FIELDS.map((field) => [field, String(limits[field])])) as LimitTexts;

/** What is wrong with the text, or null. */
export function limitProblem(field: LimitField, text: string): string | null {
  const { unit, min, max } = RULES[field];
  const value = Number(text);
  if (unit === "") {
    if (!/^\d{1,12}$/.test(text)) return "Enter a whole number.";
  } else if (!/^\d{1,15}(\.\d+)?$/.test(text)) {
    return "Enter a number, without commas.";
  }
  if (unit === "₹" && !/^\d+(\.\d{1,2})?$/.test(text)) return "Use at most two decimals.";
  if (unit === "%" && value <= 0) return "Enter more than 0.";
  if (value < min) return `Enter ${min} or more.`;
  if (max !== undefined && value > max) return `Enter ${max} or less.`;
  return null;
}

export const changedFields = (base: LimitSet, texts: LimitTexts): LimitField[] => {
  const before = limitTexts(base);
  return LIMIT_FIELDS.filter((field) => texts[field].trim() !== before[field]);
};

/** The whole set to send: `base` with the changed fields, and everything else as it came. */
export function withChanges(base: LimitSet, texts: LimitTexts): LimitSet {
  const changes = changedFields(base, texts).map((field) => {
    const text = texts[field].trim();
    return [field, RULES[field].unit === "₹" ? text : Number(text)];
  });
  return { ...base, ...(Object.fromEntries(changes) as Partial<LimitSet>) };
}
