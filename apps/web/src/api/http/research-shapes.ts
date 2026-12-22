import {
  type BacktestMetrics,
  type BacktestReport,
  type BacktestRun,
  type BacktestRunSummary,
  STRATEGIES,
} from "../types";
import { flag, list, nullable, number, object, oneOf, text, withDefault } from "./decode";
import { dataMeta } from "./market-shapes";

const strategy = oneOf(STRATEGIES);

const metrics = object<BacktestMetrics>({
  net_cagr: number,
  gross_cagr: number,
  net_sharpe: number,
  net_max_drawdown: number,
  annual_turnover: number,
  cost_drag: number,
  total_cost_inr: number,
  final_net_value: number,
});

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
    costs: text,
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
  equity: list(object({ date: text, gross: number, net: number, benchmark: number })),
  folds: list(
    object({
      fold: number,
      test_start: text,
      test_end: text,
      net_return: number,
      benchmark_return: number,
      net_sharpe: number,
    }),
  ),
  warnings: withDefault(list(text), []),
  meta: dataMeta,
});

export const backtestRun = object<BacktestRun>({ id: text, created_at: text, report });

export const backtestRuns = object<{ runs: BacktestRunSummary[] }>({
  runs: list(object({ id: text, created_at: text, strategy, metrics, synthetic: flag })),
});
