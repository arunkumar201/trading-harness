import type { BacktestReport, EquityPoint } from "@/api/types";

/** Metrics are fractions and the formatters want percent. A missing number stays missing. */
export const toPercent = (fraction: number | null | undefined): number | null =>
  typeof fraction === "number" ? fraction * 100 : null;

const YEAR_MS = 365.25 * 24 * 60 * 60 * 1000;

/** Deepest fall from an earlier high, as a fraction below zero. */
export function maxDrawdown(values: readonly number[]): number {
  let high = -Infinity;
  let worst = 0;
  for (const value of values) {
    high = Math.max(high, value);
    if (high > 0) worst = Math.min(worst, value / high - 1);
  }
  return worst;
}

export interface Comparison {
  /** The curve in rupees. */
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
  const first = equity[0];
  const last = equity.at(-1);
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
  const years = (Date.parse(last.date) - Date.parse(first.date)) / YEAR_MS;
  const growth = benchmarkFinal / spec.initial_capital;
  return {
    equity: rupees,
    benchmarkCagr: years > 0 && growth > 0 ? growth ** (1 / years) - 1 : null,
    benchmarkDrawdown: maxDrawdown(equity.map((point) => point.benchmark)),
    benchmarkFinal,
    grossFinal: last.gross * scale,
  };
}
