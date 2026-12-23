import { create } from "zustand";

import {
  BACKTEST_NUMBERS,
  BROKER_COSTS,
  STRATEGIES,
  type BacktestNumber,
  type BacktestRules,
  type BacktestSpec,
  type BrokerCosts,
  type NumberRule,
  type Strategy,
} from "@/api/types";

export type Field = BacktestNumber | "start" | "end";

/** What is typed, as text, so a half-typed number is never changed under the person's hands. */
export type FormValues = Record<Field, string> & { strategy: Strategy; costs: BrokerCosts };
export type FormErrors = Partial<Record<Field, string>>;

/** Used until the backend has sent its own, or when it can't. The backend checks each run anyway. */
export const USUAL_RULES: BacktestRules = {
  strategies: [...STRATEGIES],
  costs: [...BROKER_COSTS],
  numbers: {
    lookback: { min: 2, max: 756, whole: true, start: 126 },
    top_n: { min: 1, max: 200, whole: true, start: 5 },
    rebalance_days: { min: 1, max: 252, whole: true, start: 21 },
    initial_capital: { min: 10_000, max: 1_000_000_000_000, whole: false, start: 1_000_000 },
    slippage_bps: { min: 0, max: 500, whole: false, start: 5 },
  },
};

/** Only what the person changed, so the backend's defaults fill the rest whenever they arrive. */
export const useChanges = create<Partial<FormValues>>()(() => ({}));

/** What was picked, unless this backend doesn't have it. */
const offered = <T>(items: readonly T[], picked: T | undefined, usual: T): T =>
  items.find((item) => item === picked) ?? items[0] ?? usual;

export function formValues(changes: Partial<FormValues>, rules: BacktestRules): FormValues {
  const { lookback, top_n, rebalance_days, initial_capital, slippage_bps } = rules.numbers;
  return {
    lookback: String(lookback.start),
    top_n: String(top_n.start),
    rebalance_days: String(rebalance_days.start),
    initial_capital: String(initial_capital.start),
    slippage_bps: String(slippage_bps.start),
    start: "",
    end: "",
    ...changes,
    strategy: offered(rules.strategies, changes.strategy, "momentum"),
    costs: offered(rules.costs, changes.costs, "zerodha"),
  };
}

const numberFormat = new Intl.NumberFormat("en-IN");

/** Accepts 10,00,000 as well as 1000000. */
const toNumber = (text: string): number => {
  const plain = text.replace(/[,\s]/g, "");
  return /^\d+(\.\d+)?$/.test(plain) ? Number(plain) : Number.NaN;
};

function numberError(text: string, { min, max, whole }: NumberRule): string | undefined {
  const value = toNumber(text);
  if (value >= min && value <= max && (!whole || Number.isInteger(value))) return undefined;
  const kind = whole ? "a whole number" : "a number";
  return `Enter ${kind} from ${numberFormat.format(min)} to ${numberFormat.format(max)}.`;
}

/** `today` is YYYY-MM-DD, which sorts as text. */
export function validate(
  values: FormValues,
  today: string,
  { numbers }: BacktestRules,
): FormErrors {
  const errors: FormErrors = {};
  for (const field of BACKTEST_NUMBERS) {
    const error = numberError(values[field], numbers[field]);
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
    costs: values.costs,
    slippage_bps: toNumber(values.slippage_bps),
  };
}

/** The calendar day in India, where the market is. */
export const todayInIndia = (): string =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
