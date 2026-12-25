import type { BacktestReport, EquityPoint } from "@/api/types";

/** Metrics are fractions and the formatters want percent. A missing number stays missing. */
export const toPercent = (fraction: number | null | undefined): number | null =>
  typeof fraction === "number" ? fraction * 100 : null;

/** The backend's year. With calendar years the benchmark would not compare with the run. */
const SESSIONS_PER_YEAR = 252;

/** How far each value is below the highest one so far, as a fraction of zero or less. */
export function drawdowns(values: readonly number[]): number[] {
  let high = -Infinity;
  return values.map((value) => {
    high = Math.max(high, value);
    return high > 0 ? Math.min(0, value / high - 1) : 0;
  });
}

/** The days that the report's metrics are about: up to the day a risk limit stopped the run. */
export function tradedDays({ equity, figures }: BacktestReport): readonly EquityPoint[] {
  const stop = figures?.whole_period && figures.stopped_on;
  return stop ? equity.filter(({ date }) => date.slice(0, 10) <= stop) : equity;
}

export interface Comparison {
  /** The curve in rupees, for every day. The other numbers are about the traded days. */
  equity: EquityPoint[];
  benchmarkCagr: number | null;
  benchmarkDrawdown: number | null;
  benchmarkFinal: number | null;
  grossFinal: number | null;
}

/**
 * What the report leaves out: the benchmark's own numbers, worked out from its curve. The curve may
 * be in rupees or in multiples of the start, so it is scaled to end at the reported final value.
 */
export function compare(report: BacktestReport): Comparison {
  const { equity, metrics, spec } = report;
  const traded = tradedDays(report);
  const first = traded[0];
  const last = traded.at(-1);
  if (!first || !last) {
    return {
      equity: [],
      benchmarkCagr: null,
      benchmarkDrawdown: null,
      benchmarkFinal: null,
      grossFinal: null,
    };
  }
  const ratio = (metrics.final_net_value ?? Number.NaN) / last.net;
  const scale = Number.isFinite(ratio) && ratio > 0 ? ratio : 1;
  const rupees = equity.map(({ date, net, gross, benchmark }) => ({
    date: date.slice(0, 10),
    net: net * scale,
    gross: gross * scale,
    benchmark: benchmark * scale,
  }));
  const benchmarkFinal = last.benchmark * scale;
  const years = traded.length / SESSIONS_PER_YEAR;
  const growth = benchmarkFinal / spec.initial_capital;
  return {
    equity: rupees,
    benchmarkCagr: growth > 0 ? growth ** (1 / years) - 1 : null,
    benchmarkDrawdown: drawdowns(traded.map((point) => point.benchmark)).reduce(
      (worst, fall) => Math.min(worst, fall),
      0,
    ),
    benchmarkFinal,
    grossFinal: last.gross * scale,
  };
}
