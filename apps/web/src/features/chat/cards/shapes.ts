import { type Decode, list, nullable, number, object, oneOf, text } from "@/api/http/decode";
import { SIGNALS, TRENDS } from "@/api/http/analysis-shapes";
import { stockKey } from "@/api/http/market-shapes";

/** Shapes that only these cards read. The rest comes from `api/http`. */

const day: Decode<string> = (value, path) => {
  const { date, time } = (value ?? {}) as { date?: unknown; time?: unknown };
  // The backend's bars have a date. Those of the sample have seconds since 1970.
  return typeof time === "number"
    ? new Date(time * 1000).toISOString().slice(0, 10)
    : text(date, path);
};
const barFields = object({ close: number, high: number, low: number });

export const priceHistory = object({
  symbol: text,
  bars: list((value, path) => ({ date: day(value, path), ...barFields(value, path) })),
});

export const quoteView = object({
  symbol: text,
  price: number,
  change_pct: nullable(number),
  open: nullable(number),
  high: nullable(number),
  low: nullable(number),
  volume_traded: nullable(number),
  status: oneOf(["live", "stale", "closed"], "stale"),
});

/** Each forecast with its model: the backend sends no list of models here. */
export const chatForecasts = object({
  symbol: stockKey,
  forecasts: list(
    object({
      horizon: number,
      target_day: text,
      probability: number,
      net_expected_return: number,
      model: text,
      // A stage this version doesn't know must not pass for a model in use.
      model_stage: oneOf(["candidate", "shadow", "active", "retired"], "candidate"),
      track_record: text,
    }),
  ),
});

export const scanRows = object({
  rows: list(
    object({
      instrument: stockKey,
      price: number,
      change_pct: nullable(number),
      score: number,
      signal: oneOf(SIGNALS),
      trend: oneOf(TRENDS),
    }),
  ),
});

/** With a close and a move only when one sector was asked for. */
export const sectorStocks = object({
  instruments: list(
    object({
      symbol: stockKey,
      name: text,
      sector: text,
      close: nullable(number),
      change_pct: nullable(number),
    }),
  ),
});

export const stockNews = object({
  symbol: text,
  news: list(
    object({
      id: text,
      title: text,
      source: text,
      url: nullable(text),
      occurred_at: nullable(text),
      level: oneOf(["company", "sector", "market"], "market"),
      reason: text,
    }),
  ),
});

/** The tool gives headlines alone. The route behind the news panel adds the stocks they touch. */
export const worldNews = list(
  object({
    id: text,
    title: text,
    source: text,
    url: nullable(text),
    occurred_at: nullable(text),
  }),
);

export const measures = object({
  since: text,
  sessions: number,
  total_return: object({ value: nullable(number), reason: nullable(text) }),
  max_drawdown: object({ value: nullable(number), reason: nullable(text) }),
  benchmark: object({ total_return: object({ value: nullable(number), reason: nullable(text) }) }),
});
