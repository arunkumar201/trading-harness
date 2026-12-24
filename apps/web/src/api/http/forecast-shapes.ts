import type {
  ForecastHistory,
  ForecastModel,
  ForecastRankings,
  ForecastView,
  RankedForecast,
  StockForecasts,
} from "../types";
import { type Decode, flag, list, nullable, number, object, oneOf, record, text } from "./decode";
import { stockKey } from "./market-shapes";

const model = object<ForecastModel>({
  id: text,
  // A stage this version doesn't know must not pass for a model in use.
  stage: oneOf(["candidate", "shadow", "active", "retired"], "candidate"),
  approved: flag,
  trained_until: text,
  synthetic: flag,
  test: nullable(
    object({
      sessions: number,
      net_per_period: nullable(number),
      low: nullable(number),
      high: nullable(number),
      failed_checks: number,
    }),
  ),
  track_record: object({
    finished: number,
    right: number,
    right_share: nullable(number),
    gain_share: nullable(number),
    sessions: number,
    since: nullable(text),
    needed: number,
    enough: flag,
    waiting: number,
    without_result: number,
    late: number,
    calibration: list(
      object({
        low: number,
        high: number,
        forecasts: number,
        mean_probability: number,
        gain_share: number,
        gain_low: number,
        gain_high: number,
      }),
    ),
  }),
});

const forecast = object<ForecastView>({
  id: text,
  symbol: stockKey,
  model_id: text,
  model_retired: flag,
  horizon: number,
  as_of: text,
  target_day: text,
  made_at: text,
  late: flag,
  probability: number,
  probability_target: number,
  probability_loss: number,
  target: number,
  loss: number,
  expected_return: number,
  round_trip_cost: number,
  net_expected_return: number,
  reasons: nullable(list(object({ measure: text, effect: oneOf(["raised", "lowered"]) }))),
  breaks_at: number,
  watched: flag,
  left_out: nullable(text),
  result: oneOf(["waiting", "right", "wrong", "none"]),
  actual_return: nullable(number),
  synthetic: flag,
});

export const stockForecasts = object<StockForecasts>({
  symbol: stockKey,
  forecasts: list(forecast),
  without: list(
    object({ model_id: text, horizon: number, as_of: text, made_at: text, reason: text }),
  ),
  models: list(model),
  synthetic: flag,
});

export const forecastHistory = object<ForecastHistory>({
  symbol: stockKey,
  horizon: number,
  forecasts: list(forecast),
  models: list(model),
  synthetic: flag,
});

const ranked = list(object<RankedForecast>({ rank: number, score: number, forecast }));

const counts: Decode<Record<string, number>> = (value, path) =>
  Object.fromEntries(
    Object.entries(record(value, path)).map(([key, count]) => [
      key,
      number(count, `${path}.${key}`),
    ]),
  );

export const forecastRankings = object<ForecastRankings>({
  horizon: number,
  as_of: nullable(text),
  model: nullable(model),
  held_back: flag,
  bearish_tested: flag,
  bullish: ranked,
  bearish: ranked,
  nearest: list(forecast),
  considered: number,
  left_out: counts,
  without_forecast: number,
  synthetic: flag,
});
