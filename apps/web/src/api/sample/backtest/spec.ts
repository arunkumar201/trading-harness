import { ApiError } from "../../client";
import { STRATEGIES, type BacktestRules, type BacktestSpec } from "../../types";

/** A name for "no charges". Any other name gets Indian delivery charges. */
export const FREE = "zero";
export const MIN_DAYS = 40;
const MAX_LOOKBACK = 252;
const MAX_HELD = 1000;
const MIN_CAPITAL = 10_000;
const MAX_SLIPPAGE = 500;

/** The same limits that `checkSpec` holds to. Every broker's charges are alike here, so one is offered. */
export const SAMPLE_RULES: BacktestRules = {
  strategies: [...STRATEGIES],
  costs: ["zerodha", FREE],
  numbers: {
    lookback: { min: 2, max: MAX_LOOKBACK, whole: true, start: 126 },
    top_n: { min: 1, max: MAX_HELD, whole: true, start: 5 },
    rebalance_days: { min: 1, max: MAX_LOOKBACK, whole: true, start: 21 },
    initial_capital: { min: MIN_CAPITAL, max: 1e12, whole: false, start: 1_000_000 },
    slippage_bps: { min: 0, max: MAX_SLIPPAGE, whole: false, start: 5 },
  },
};

const invalid = (message: string) => new ApiError("invalid_backtest", message, 422);

const isWhole = (value: number, from: number, to: number) =>
  Number.isInteger(value) && value >= from && value <= to;

const isDate = (value: string) =>
  /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value));

export function checkSpec(spec: BacktestSpec, isKnown: (symbol: string) => boolean): void {
  if (!STRATEGIES.includes(spec.strategy)) throw invalid("Pick one of the listed strategies.");
  const unknown = spec.symbols?.find((symbol) => !isKnown(symbol));
  if (unknown !== undefined) throw invalid(`${unknown} is not in the sample market.`);
  if (spec.symbols?.length === 0) throw invalid("Pick at least one symbol.");
  // One day has no spread to measure, so a mean needs two.
  if (!isWhole(spec.lookback, 2, MAX_LOOKBACK)) {
    throw invalid(`Lookback must be a whole number from 2 to ${MAX_LOOKBACK} days.`);
  }
  if (!isWhole(spec.top_n, 1, MAX_HELD)) throw invalid("Hold at least one symbol.");
  if (!isWhole(spec.rebalance_days, 1, MAX_LOOKBACK)) {
    throw invalid(`Rebalance every 1 to ${MAX_LOOKBACK} days.`);
  }
  if (!Number.isFinite(spec.initial_capital) || spec.initial_capital < MIN_CAPITAL) {
    throw invalid("Start with ₹10,000 or more.");
  }
  if (!(spec.slippage_bps >= 0 && spec.slippage_bps <= MAX_SLIPPAGE)) {
    throw invalid("Slippage must be from 0 to 500 basis points.");
  }
  for (const date of [spec.start, spec.end]) {
    if (date !== null && !isDate(date)) throw invalid("Dates must look like 2026-01-31.");
  }
  if (spec.start && spec.end && spec.start >= spec.end) {
    throw invalid("The start date must be before the end date.");
  }
}

/** The days to test, by place in `dates`. Signals need `lookback` finished days before the first. */
export function testRange(
  dates: readonly string[],
  spec: BacktestSpec,
): { from: number; to: number; movedStart: boolean } {
  const earliest = spec.strategy === "equal_weight" ? 0 : spec.lookback + 1;
  const { start, end } = spec;
  const asked = start === null ? 0 : dates.findIndex((date) => date >= start);
  const from = asked < 0 ? dates.length : Math.max(earliest, asked);
  const to = end === null ? dates.length - 1 : dates.findLastIndex((date) => date <= end);
  if (to - from + 1 < MIN_DAYS) {
    throw invalid(
      `A test needs ${MIN_DAYS} trading days after the lookback. The sample has ${dates[0] ?? ""} to ${dates.at(-1) ?? ""}.`,
    );
  }
  const movedStart = start !== null && (asked < earliest || (dates[0] ?? "") > start);
  return { from, to, movedStart };
}
