import type {
  AlertNotifications,
  AlertTrigger,
  ForecastScores,
  PredictionModel,
  RankedStock,
  ServerAlert,
  StockForecast,
  StockForecasts,
  StockRankings,
} from "../types";
import {
  type Decode,
  flag,
  list,
  nullable,
  number,
  object,
  oneOf,
  record,
  ShapeError,
  text,
  withDefault,
} from "./decode";

/** The `data` of tool results from packages/prediction and packages/monitoring. */

const modelStatus = oneOf(["approved", "experimental"]);
const dataKind = oneOf(["real", "sample"]);

const forecast = object<StockForecast>({
  forecast_id: text,
  instrument_id: text,
  as_of_session: text,
  is_backfill: flag,
  spec: object({ horizon: number, target: number, loss: number }),
  expected_return: number,
  net_expected_return: number,
  prob_positive: number,
  prob_target: number,
  prob_loss: number,
  round_trip_cost: number,
  model_id: text,
  model_status: modelStatus,
  data_kind: dataKind,
});

export const stockForecasts = object<StockForecasts>({
  instrument_id: text,
  forecasts: list(forecast),
});

const rankedStocks = list(object<RankedStock>({ rank: number, score: number, forecast }));

const counts: Decode<Record<string, number>> = (value, path) =>
  Object.fromEntries(
    Object.entries(record(value, path)).map(([key, count]) => [
      key,
      number(count, `${path}.${key}`),
    ]),
  );

export const stockRankings = object<StockRankings>({
  model_id: nullable(text),
  data_kind: nullable(dataKind),
  as_of_session: nullable(text),
  bullish: rankedStocks,
  bearish: rankedStocks,
  considered: number,
  rejected: counts,
  note: text,
  model_status: nullable(modelStatus),
});

export const predictionModels = object<{ models: PredictionModel[] }>({
  models: list(
    object({
      model_id: text,
      checks_passed: number,
      checks_total: number,
      failed_checks: list(text),
    }),
  ),
});

export const forecastScorecard = object<{ scorecard: { overall: ForecastScores } }>({
  scorecard: object({
    overall: object({
      total: number,
      n: number,
      unresolved: number,
      pending: number,
      late: number,
      warnings: list(text),
      hit_rate: nullable(number),
      hit_rate_ci95: nullable(object({ low: number, high: number })),
      base_rate: nullable(number),
      brier_score: nullable(number),
      mean_net_return: nullable(number),
    }),
  }),
});

/** Python writes a Decimal as text: "1300.50". */
const decimal: Decode<number> = (value, path) =>
  number(typeof value === "string" && value.trim() ? Number(value) : value, path);

const side = oneOf(["above", "below"]);

type TriggerOf<K extends AlertTrigger["kind"]> = Extract<AlertTrigger, { kind: K }>;

const TRIGGERS: { [K in AlertTrigger["kind"]]: Decode<TriggerOf<K>> } = {
  price_level: object({ kind: oneOf(["price_level"]), side, level: decimal }),
  percent_move: object({
    kind: oneOf(["percent_move"]),
    direction: oneOf(["up", "down", "either"]),
    pct: decimal,
    window_seconds: nullable(number),
  }),
  volume_jump: object({ kind: oneOf(["volume_jump"]), multiple: number, interval: text }),
  indicator: object({
    kind: oneOf(["indicator"]),
    indicator: text,
    side,
    period: number,
    level: nullable(number),
    interval: text,
  }),
  event: object({
    kind: oneOf(["event"]),
    kinds: list(text),
    tags: list(text),
    keywords: list(text),
    min_severity: number,
    verified_only: flag,
  }),
  stale_feed: object({ kind: oneOf(["stale_feed"]), seconds: number }),
  daily_loss: object({ kind: oneOf(["daily_loss"]), pct_of_limit: decimal }),
};

const trigger: Decode<AlertTrigger> = (value, path) => {
  const kind = record(value, path)["kind"];
  if (typeof kind !== "string" || !Object.hasOwn(TRIGGERS, kind)) {
    throw new ShapeError(`${path}.kind`);
  }
  return TRIGGERS[kind as AlertTrigger["kind"]](value, path);
};

export const serverAlerts = object<{ alerts: ServerAlert[] }>({
  alerts: list(
    object({
      id: text,
      status: oneOf(["active", "paused", "done", "archived"]),
      created_at: text,
      fired_on_sample: withDefault(flag, false),
      name: text,
      instrument_id: nullable(text),
      trigger,
      repeat: oneOf(["once", "every"]),
      expires_at: nullable(text),
    }),
  ),
});

export const alertNotifications = object<AlertNotifications>({
  notifications: list(
    object({
      seq: number,
      id: text,
      title: text,
      body: text,
      severity: oneOf(["info", "warning", "critical"]),
      instrument_id: nullable(text),
      is_sample: flag,
      created_at: text,
      read_at: nullable(text),
    }),
  ),
  unread: number,
});
