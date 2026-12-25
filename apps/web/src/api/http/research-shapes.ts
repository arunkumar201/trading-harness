import {
  BACKTEST_NUMBERS,
  BACKTEST_STATES,
  type BacktestFigures,
  type BacktestJob,
  type BacktestMetrics,
  type BacktestPeriod,
  type BacktestReport,
  type BacktestRules,
  type BacktestRun,
  type BacktestRunCard,
  type BacktestRunSummary,
  type BacktestStarted,
  BROKER_COSTS,
  type EquityPoint,
  type NumberRule,
  STRATEGIES,
} from "../types";
import {
  type Decode,
  flag,
  list,
  money,
  nullable,
  number,
  object,
  oneOf,
  record,
  ShapeError,
  text,
  withDefault,
} from "./decode";
import { dataMeta } from "./market-shapes";

const strategy = oneOf(STRATEGIES);

export const backtestMetrics = object<BacktestMetrics>({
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

const counts: Decode<Record<string, number>> = (value, path) =>
  Object.fromEntries(
    Object.entries(record(value, path)).map(([key, count]) => [
      key,
      number(count, `${path}.${key}`),
    ]),
  );

const figures = object<Required<BacktestFigures>>({
  lookahead: nullable(list(object({ day: text, symbols: list(text) }))),
  orders_filled: number,
  orders_refused: counts,
  orders_cancelled: counts,
  stopped_on: nullable(text),
  whole_period: withDefault(
    nullable(
      object<BacktestPeriod>({
        from: text,
        to: text,
        sessions: number,
        metrics: object({
          annual_return: nullable(number),
          sharpe: nullable(number),
          max_drawdown: nullable(number),
          final_value: nullable(number),
        }),
      }),
    ),
    null,
  ),
});

const runCard = object<BacktestRunCard>({
  versions: object({ data: text, code: text, limits: text, charges: text }),
  commit: nullable(text),
  uncommitted: nullable(flag),
  result_hash: text,
  spec: object({
    limits: object({
      max_order_value: money,
      max_position_pct: number,
      max_sector_pct: number,
      max_open_positions: number,
      max_daily_loss: money,
      max_drawdown_pct: number,
    }),
  }),
});

const report = object<Required<BacktestReport>>({
  spec: object({
    strategy,
    symbols: nullable(list(text)),
    start: nullable(text),
    end: nullable(text),
    lookback: number,
    top_n: number,
    rebalance_days: number,
    initial_capital: number,
    costs: oneOf(BROKER_COSTS),
    slippage_bps: number,
  }),
  metrics: backtestMetrics,
  costs: object({
    brokerage: number,
    stt: number,
    exchange: number,
    sebi: number,
    gst: number,
    stamp_duty: number,
    slippage: number,
    dp: withDefault(number, 0),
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
  engine: withDefault(oneOf(["quick", "paper"]), "quick"),
  strategy_version: nullable(number),
  figures: nullable(figures),
  run_card: nullable(runCard),
  trades: nullable(
    list(
      object({
        symbol: text,
        quantity: number,
        entry_day: text,
        entry_price: number,
        exit_day: nullable(text),
        exit_price: nullable(number),
        charges: number,
        net_profit: nullable(number),
      }),
    ),
  ),
  trades_left_out: withDefault(number, 0),
});

export const backtestRun = object<BacktestRun>({ id: text, created_at: text, report });

export const backtestStarted: Decode<BacktestStarted> = (value, path) => {
  const started = record(value, path);
  return {
    id: text(started["id"], "id"),
    run: started["report"] == null ? null : backtestRun(value, path),
  };
};

export const backtestJobs = object<{ jobs: BacktestJob[] }>({
  // A backend from before background runs has no list of them.
  jobs: withDefault(
    list(
      object<BacktestJob>({
        id: text,
        created_at: text,
        strategy,
        state: oneOf(BACKTEST_STATES),
        progress: object({ done: number, total: number }),
        cancel_requested: flag,
        error: nullable(text),
      }),
    ),
    [],
  ),
});

export const backtestRuns = object<{ runs: BacktestRunSummary[] }>({
  runs: list(
    object({
      id: text,
      created_at: text,
      strategy,
      engine: withDefault(oneOf(["quick", "paper"]), "quick"),
      metrics: backtestMetrics,
      synthetic: flag,
    }),
  ),
});

/** The choices of an `enum` that this version knows. */
const choices =
  <const T extends string>(known: readonly T[]): Decode<T[]> =>
  (value, path) => {
    const offered = list(text)(record(value, path)["enum"], `${path}.enum`);
    const kept = known.filter((item) => offered.includes(item));
    if (!kept.length) throw new ShapeError(`${path}.enum`);
    return kept;
  };

const numberRule: Decode<NumberRule> = (value, path) => {
  const rule = record(value, path);
  return {
    min: number(rule["minimum"], `${path}.minimum`),
    max: number(rule["maximum"], `${path}.maximum`),
    whole: rule["type"] === "integer",
    start: number(rule["default"], `${path}.default`),
  };
};

/** The input schema of the `run_backtest` tool, found in the answer of GET /api/v1/tools. */
export const backtestRules: Decode<BacktestRules> = (value, path) => {
  const tools = list(record)(record(value, path)["tools"], "tools");
  const schema = record(
    tools.find(({ name }) => name === "run_backtest")?.["input_schema"],
    "run_backtest.input_schema",
  );
  const at = "run_backtest.input_schema.properties";
  const fields = record(schema["properties"], at);
  const rule = (field: string) => numberRule(fields[field], `${at}.${field}`);
  return {
    strategies: choices(STRATEGIES)(fields["strategy"], `${at}.strategy`),
    costs: choices(BROKER_COSTS)(fields["costs"], `${at}.costs`),
    numbers: Object.fromEntries(
      BACKTEST_NUMBERS.map((field) => [field, rule(field)]),
    ) as BacktestRules["numbers"],
  };
};
