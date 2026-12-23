import type {
  AlertNotifications,
  AlertTrigger,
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
  data_kind: oneOf(["real", "sample"]),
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
  as_of_session: nullable(text),
  bullish: rankedStocks,
  bearish: rankedStocks,
  considered: number,
  rejected: counts,
  note: text,
  model_status: nullable(modelStatus),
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
