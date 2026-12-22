import { create } from "zustand";

import type { BacktestSpec, Strategy } from "@/api/types";

export type NumberField =
  "lookback" | "top_n" | "rebalance_days" | "initial_capital" | "slippage_bps";
export type Field = NumberField | "start" | "end";

/** What is typed, as text, so a half-typed number is never changed under the person's hands. */
export type FormValues = Record<Field, string> & { strategy: Strategy };
export type FormErrors = Partial<Record<Field, string>>;

interface Range {
  min: number;
  max: number;
  whole: boolean;
}

/** The limits of the backend. How much history there is, only the backend knows. */
export const RANGES: Record<NumberField, Range> = {
  lookback: { min: 2, max: 756, whole: true },
  top_n: { min: 1, max: 200, whole: true },
  rebalance_days: { min: 1, max: 252, whole: true },
  initial_capital: { min: 10_000, max: 1_000_000_000_000, whole: false },
  slippage_bps: { min: 0, max: 500, whole: false },
};

export const DEFAULTS: FormValues = {
  strategy: "momentum",
  lookback: "126",
  top_n: "5",
  rebalance_days: "21",
  initial_capital: "1000000",
  slippage_bps: "5",
  start: "",
  end: "",
};

/** Kept here so that looking at another tab doesn't clear the form. */
export const useFormValues = create<FormValues>()(() => DEFAULTS);

const numberFormat = new Intl.NumberFormat("en-IN");
const isNumberField = (field: string): field is NumberField => field in RANGES;

/** Accepts 10,00,000 as well as 1000000. */
const toNumber = (text: string): number => {
  const plain = text.replace(/[,\s]/g, "");
  return /^\d+(\.\d+)?$/.test(plain) ? Number(plain) : Number.NaN;
};

function numberError(text: string, { min, max, whole }: Range): string | undefined {
  const value = toNumber(text);
  if (value >= min && value <= max && (!whole || Number.isInteger(value))) return undefined;
  const kind = whole ? "a whole number" : "a number";
  return `Enter ${kind} from ${numberFormat.format(min)} to ${numberFormat.format(max)}.`;
}

/** `today` is YYYY-MM-DD, which sorts as text. */
export function validate(values: FormValues, today: string): FormErrors {
  const errors: FormErrors = {};
  for (const [field, range] of Object.entries(RANGES)) {
    if (!isNumberField(field)) continue;
    const error = numberError(values[field], range);
    if (error) errors[field] = error;
  }
  const { start, end } = values;
  if (start > today) errors.start = "Pick a day that is not in the future.";
  if (end > today) errors.end = "Pick a day that is not in the future.";
  else if (start && end && end <= start) errors.end = "Pick a day after the start.";
  return errors;
}

export function toSpec(values: FormValues): BacktestSpec {
  return {
    strategy: values.strategy,
    symbols: null,
    start: values.start || null,
    end: values.end || null,
    lookback: toNumber(values.lookback),
    top_n: toNumber(values.top_n),
    rebalance_days: toNumber(values.rebalance_days),
    initial_capital: toNumber(values.initial_capital),
    costs: "zerodha",
    slippage_bps: toNumber(values.slippage_bps),
  };
}

/** The calendar day in India, where the market is. */
export const todayInIndia = (): string =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
