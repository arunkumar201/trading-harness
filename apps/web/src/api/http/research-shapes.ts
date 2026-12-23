import {
  type BacktestMetrics,
  type BacktestReport,
  type BacktestRun,
  type BacktestRunSummary,
  type EquityPoint,
  STRATEGIES,
} from "../types";
import {
  type Decode,
  flag,
  list,
  nullable,
  number,
  object,
  oneOf,
  text,
  withDefault,
} from "./decode";
import { dataMeta } from "./market-shapes";

const strategy = oneOf(STRATEGIES);

const metrics = object<BacktestMetrics>({
  net_cagr: nullable(number),
  gross_cagr: nullable(number),
  net_sharpe: nullable(number),
  net_max_drawdown: nullable(number),
  annual_turnover: nullable(number),
  cost_drag: nullable(number),
  total_cost_inr: nullable(number),
  final_net_value: nullable(number),
});

const curvePoint = object({
  date: text,
  gross: nullable(number),
  net: nullable(number),
  benchmark: nullable(number),
});

/** A day without a value can't be drawn, so it is left out. */
const equityCurve: Decode<EquityPoint[]> = (value, path) =>
  list(curvePoint)(value, path).flatMap(({ date, gross, net, benchmark }) =>
    gross === null || net === null || benchmark === null ? [] : [{ date, gross, net, benchmark }],
  );

const report = object<BacktestReport>({
  spec: object({
    strategy,
    symbols: nullable(list(text)),
    start: nullable(text),
    end: nullable(text),
    lookback: number,
    top_n: number,
    rebalance_days: number,
    initial_capital: number,
    costs: oneOf(["zerodha", "upstox", "fyers", "dhan", "full_service", "zero"]),
    slippage_bps: number,
  }),
  metrics,
  costs: object({
    brokerage: number,
    stt: number,
    exchange: number,
    sebi: number,
    gst: number,
    stamp_duty: number,
    slippage: number,
  }),
  equity: equityCurve,
  folds: list(
    object({
      fold: number,
      test_start: text,
      test_end: text,
      net_return: nullable(number),
      benchmark_return: nullable(number),
      net_sharpe: nullable(number),
    }),
  ),
  warnings: withDefault(list(text), []),
  meta: dataMeta,
});

export const backtestRun = object<BacktestRun>({ id: text, created_at: text, report });

export const backtestRuns = object<{ runs: BacktestRunSummary[] }>({
  runs: list(object({ id: text, created_at: text, strategy, metrics, synthetic: flag })),
});
