import type { BacktestMetrics, Fold } from "../../types";
import { at } from "../money";
import { sum, type Simulation } from "./simulate";

const DAYS_IN_YEAR = 252;
export const FOLDS = 4;

function returns(equity: readonly number[], start: number): number[] {
  return equity.map((value, i) => value / (i === 0 ? start : at(equity, i - 1)) - 1);
}

export function cagr(equity: readonly number[], start: number): number {
  const growth = at(equity, equity.length - 1) / start;
  return growth <= 0 ? -1 : growth ** (DAYS_IN_YEAR / equity.length) - 1;
}

/** Standard deviation of a sample. */
export function deviation(values: readonly number[]): number {
  const mean = sum(values) / values.length;
  return Math.sqrt(sum(values.map((value) => (value - mean) ** 2)) / (values.length - 1));
}

/** Standard deviation of the daily returns, for a year. */
export const volatility = (equity: readonly number[], start: number): number =>
  deviation(returns(equity, start)) * Math.sqrt(DAYS_IN_YEAR);

/** Yearly Sharpe ratio over a risk-free rate of zero. */
export function sharpe(equity: readonly number[], start: number): number {
  const daily = returns(equity, start);
  if (daily.length < 2) return 0;
  const mean = sum(daily) / daily.length;
  const spread = deviation(daily);
  return spread < 1e-9 ? 0 : (mean / spread) * Math.sqrt(DAYS_IN_YEAR);
}

/** The deepest fall from a peak, as a fraction of zero or less: -0.2 is a fall of 20%. */
export function maxDrawdown(equity: readonly number[], start: number): number {
  let peak = start;
  let worst = 0;
  for (const value of equity) {
    peak = Math.max(peak, value);
    worst = Math.min(worst, value / peak - 1);
  }
  return worst;
}

export function backtestMetrics(
  net: Simulation,
  gross: Simulation,
  capital: number,
): BacktestMetrics {
  const years = net.equity.length / DAYS_IN_YEAR;
  const average = sum(net.equity) / net.equity.length;
  const netCagr = cagr(net.equity, capital);
  const grossCagr = cagr(gross.equity, capital);
  return {
    net_cagr: netCagr,
    gross_cagr: grossCagr,
    net_sharpe: sharpe(net.equity, capital),
    net_max_drawdown: maxDrawdown(net.equity, capital),
    // Half of buys plus sells, so 1 means the whole account was replaced once in a year.
    annual_turnover: average > 0 ? net.traded / 2 / average / years : 0,
    cost_drag: grossCagr - netCagr,
    total_cost_inr: sum(Object.values(net.costs)),
    final_net_value: at(net.equity, net.equity.length - 1),
  };
}

/**
 * Four test periods in a row. The rules have no numbers fitted to the past, so there is nothing to
 * train between them: each shows how the same rule did on days the ones before had not seen.
 */
export function walkForward(
  dates: readonly string[],
  net: readonly number[],
  benchmark: readonly number[],
  capital: number,
): Fold[] {
  return Array.from({ length: FOLDS }, (_, i) => {
    const from = Math.floor((dates.length * i) / FOLDS);
    const to = Math.floor((dates.length * (i + 1)) / FOLDS);
    const startOf = (values: readonly number[]) => (from === 0 ? capital : at(values, from - 1));
    const part = net.slice(from, to);
    return {
      fold: i + 1,
      test_start: dates[from] ?? "",
      test_end: dates[to - 1] ?? "",
      net_return: at(net, to - 1) / startOf(net) - 1,
      benchmark_return: at(benchmark, to - 1) / startOf(benchmark) - 1,
      net_sharpe: sharpe(part, startOf(net)),
    };
  });
}
