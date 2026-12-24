import { toKey } from "@/lib/instrument";

import { ApiError } from "../client";
import type {
  CalibrationGroup,
  ForecastHistory,
  ForecastModel,
  ForecastRankings,
  ForecastView,
  RankedForecast,
  StockForecasts,
} from "../types";
import type { SampleMarket } from "./market/market";
import { createRandom } from "./market/random";
import { isoDate, isTradingDay } from "./market/session";
import { at, toRupees } from "./money";

/**
 * Forecasts in the shape of the API. The chances are drawn at random from the seed and know nothing
 * about where the sample prices go, so no model here is ever better than a coin.
 */

interface SampleModel {
  id: string;
  stage: "shadow" | "retired";
  horizon: 1 | 5 | 10 | 20;
  target: number;
  loss: number;
  /** Its first and last forecast, in sessions before the newest. */
  first: number;
  last: number;
}

const DAY = { horizon: 1, target: 0.02, loss: 0.02 } as const;
const WEEK = { horizon: 5, target: 0.03, loss: 0.03 } as const;
const FORTNIGHT = { horizon: 10, target: 0.05, loss: 0.05 } as const;
const MONTH = { horizon: 20, target: 0.08, loss: 0.06 } as const;
const MODELS: readonly SampleModel[] = [
  { id: "sample-random-h1-a", stage: "shadow", ...DAY, first: 30, last: 0 },
  { id: "sample-random-h5-a", stage: "retired", ...WEEK, first: 60, last: 31 },
  { id: "sample-random-h5-b", stage: "shadow", ...WEEK, first: 30, last: 0 },
  { id: "sample-random-h10-a", stage: "shadow", ...FORTNIGHT, first: 30, last: 0 },
  // So young that only one day of it is over: its track record is too short.
  { id: "sample-random-h20-a", stage: "shadow", ...MONTH, first: 20, last: 0 },
];

const NEEDED = 100;
const ROUND_TRIP_COST = 0.0035;
const TURNOVER_SESSIONS = 20;
/** 19:00 IST, in milliseconds after midnight UTC. */
const MADE_AT = 13.5 * 3_600_000;

// The limits of the service's RankingPolicy.
const MIN_NET_RETURN = 0.005;
const BULLISH_MIN_PROB = 0.55;
const BEARISH_MAX_PROB = 0.45;
const BULLISH_MAX_PROB_LOSS = 0.5;
const MIN_TURNOVER = 2e7;
const MOST_RANKED = 10;

const round = (value: number, digits = 6): number => Number(value.toFixed(digits));
const chance = (value: number): number => round(Math.min(0.95, Math.max(0.05, value)), 4);

/** A gain followed a chance of 50% or more, or none followed a lower one. */
const wasRight = (probability: number, change: number): boolean =>
  probability >= 0.5 === change > 0;

function sessionsAfter(day: number, count: number): number {
  let found = day;
  for (let left = count; left > 0;) {
    found += 1;
    if (isTradingDay(found)) left -= 1;
  }
  return found;
}

/** The 95% range of a share, by Wilson's formula. */
function shareRange(hits: number, count: number): [number, number] {
  const z = 1.96;
  const share = hits / count;
  const scale = 1 + z ** 2 / count;
  const centre = (share + z ** 2 / (2 * count)) / scale;
  const half = (z * Math.sqrt((share * (1 - share)) / count + z ** 2 / (4 * count ** 2))) / scale;
  return [Math.max(0, centre - half), Math.min(1, centre + half)];
}

export type SampleForecasts = ReturnType<typeof sampleForecasts>;

export function sampleForecasts(market: SampleMarket, seed: number) {
  let records = new Map<string, ForecastModel>();
  let recordsOf = -1;

  // As on the backend, only NSE listings: a company's BSE price would count it twice.
  const stocks = market.instruments.filter(({ exchange }) => exchange === "NSE");
  const newest = () => market.days.length - 1;

  /** What the model drew for a stock after the close of a session. */
  function draw(symbol: string, model: SampleModel, index: number) {
    const day = at(market.days, index);
    const volatility = stocks.find((i) => i.symbol === symbol)?.volatility ?? 0.01;
    const random = createRandom(seed, "forecast", symbol, model.horizon, day);
    const spread = volatility * Math.sqrt(model.horizon);
    /** How far from nothing the forecast leans, in spreads. */
    const lean = random.gauss() * 0.4;
    return { day, spread, lean, probability: chance(0.5 + lean * 0.35) };
  }

  /** Bought at the next open and sold at the close of the target day. Null while it isn't over. */
  function changeAfter(symbol: string, model: SampleModel, index: number): number | null {
    if (index + model.horizon > newest()) return null;
    const { open, close } = market.daily(symbol);
    return at(close, index + model.horizon) / at(open, index + 1) - 1;
  }

  function forecast(symbol: string, model: SampleModel, index: number): ForecastView {
    const { day, spread, lean, probability } = draw(symbol, model, index);
    const daily = market.daily(symbol);
    const expected = round(lean * spread);
    const touch = (level: number, way: 1 | -1) =>
      chance(Math.exp(-(level / spread) * 0.8) + way * lean * 0.2);
    const turnover = Array.from(
      { length: TURNOVER_SESSIONS },
      (_, i) => toRupees(at(daily.close, index - i)) * at(daily.volume, index - i),
    ).sort((a, b) => a - b);
    const change = changeAfter(symbol, model, index);
    const made = {
      probability,
      probability_loss: touch(model.loss, -1),
      expected_return: expected,
    };
    return {
      ...made,
      id: `fc_sample-${toKey(symbol)}-${model.horizon}-${day}`.toLowerCase(),
      symbol,
      model_id: model.id,
      model_retired: model.stage === "retired",
      horizon: model.horizon,
      as_of: isoDate(day),
      target_day: isoDate(sessionsAfter(day, model.horizon)),
      made_at: new Date(Date.parse(isoDate(day)) + MADE_AT).toISOString(),
      late: false,
      probability_target: touch(model.target, 1),
      target: model.target,
      loss: model.loss,
      round_trip_cost: ROUND_TRIP_COST,
      net_expected_return: round(expected - ROUND_TRIP_COST),
      // A chance drawn at random has none to give.
      reasons: null,
      breaks_at: round(
        toRupees(at(daily.close, index)) * (expected >= 0 ? 1 - model.loss : 1 + model.loss),
        2,
      ),
      watched: false,
      left_out: failedLimit(made, at(turnover, TURNOVER_SESSIONS / 2)),
      result: change === null ? "waiting" : wasRight(probability, change) ? "right" : "wrong",
      actual_return: change === null ? null : round(change),
      synthetic: true,
    };
  }

  function withRecord(model: SampleModel): ForecastModel {
    if (recordsOf !== newest()) {
      records = new Map();
      recordsOf = newest();
    }
    const known = records.get(model.id);
    if (known) return known;
    const finished: { probability: number; gained: boolean; right: boolean }[] = [];
    const ended = new Set<number>();
    const from = newest() - model.first;
    const to = newest() - model.last;
    let waiting = 0;
    for (let index = from; index <= to; index += 1) {
      for (const { symbol } of stocks) {
        const change = changeAfter(symbol, model, index);
        if (change === null) {
          waiting += 1;
          continue;
        }
        const { probability } = draw(symbol, model, index);
        finished.push({ probability, gained: change > 0, right: wasRight(probability, change) });
        ended.add(index);
      }
    }
    const right = finished.filter((one) => one.right).length;
    const gained = finished.filter((one) => one.gained).length;
    const made: ForecastModel = {
      id: model.id,
      stage: model.stage,
      approved: false,
      trained_until: isoDate(at(market.days, from - 1)),
      synthetic: true,
      test: null,
      track_record: {
        finished: finished.length,
        right,
        right_share: finished.length ? right / finished.length : null,
        gain_share: finished.length ? gained / finished.length : null,
        sessions: ended.size,
        since: finished.length ? isoDate(at(market.days, from)) : null,
        needed: NEEDED,
        enough: finished.length >= NEEDED,
        waiting,
        without_result: 0,
        late: 0,
        calibration: calibration(finished),
      },
    };
    records.set(model.id, made);
    return made;
  }

  function known(symbol: string): string {
    const key = toKey(symbol);
    if (!market.has(key)) {
      throw new ApiError("unknown_symbol", `${key} is not in the sample market.`, 404);
    }
    return key;
  }

  const modelsFor = (symbol: string, horizon: number | null) =>
    MODELS.filter(
      (model) =>
        (horizon ?? model.horizon) === model.horizon && stocks.some((one) => one.symbol === symbol),
    );

  return {
    stock(symbol: string, horizon: number | null): StockForecasts {
      const key = known(symbol);
      const models = modelsFor(key, horizon).filter(({ stage }) => stage !== "retired");
      return {
        symbol: key,
        forecasts: models.map((model) => forecast(key, model, newest())),
        without: [],
        models: models.map(withRecord),
        synthetic: true,
      };
    },

    history(symbol: string, horizon: number): ForecastHistory {
      const key = known(symbol);
      const models = modelsFor(key, horizon);
      return {
        symbol: key,
        horizon,
        forecasts: models
          .flatMap((model) =>
            Array.from({ length: model.first - model.last + 1 }, (_, i) =>
              forecast(key, model, newest() - model.last - i),
            ),
          )
          .sort((a, b) => b.as_of.localeCompare(a.as_of)),
        models: models.map(withRecord),
        synthetic: true,
      };
    },

    rankings(horizon: number, allowExperimental: boolean): ForecastRankings {
      const model = MODELS.find((one) => one.horizon === horizon && one.stage !== "retired");
      const views = model ? stocks.map(({ symbol }) => forecast(symbol, model, newest())) : [];
      const left_out: Record<string, number> = {};
      for (const { left_out: limit } of views) {
        if (limit) left_out[limit] = (left_out[limit] ?? 0) + 1;
      }
      const top = (side: 1 | -1): RankedForecast[] =>
        views
          .filter((view) => !view.left_out && view.expected_return >= 0 === side > 0)
          .map((view) => ({ view, score: score(view) }))
          .sort((a, b) => side * (b.score - a.score))
          .slice(0, MOST_RANKED)
          .map((one, i) => ({ rank: i + 1, score: one.score, forecast: one.view }));
      return {
        horizon,
        as_of: model ? isoDate(at(market.days, newest())) : null,
        model: model ? withRecord(model) : null,
        held_back: !!model && !allowExperimental,
        bearish_tested: false,
        bullish: allowExperimental ? top(1) : [],
        bearish: allowExperimental ? top(-1) : [],
        nearest: allowExperimental
          ? views
              .filter((view) => view.left_out)
              .sort((a, b) => b.net_expected_return - a.net_expected_return)
              .slice(0, MOST_RANKED)
          : [],
        considered: views.length,
        left_out,
        without_forecast: 0,
        synthetic: true,
      };
    },
  };

  /** What is left after costs for each unit of the usual move. */
  function score({ expected_return: expected, symbol, horizon }: ForecastView): number {
    const net = expected - Math.sign(expected) * ROUND_TRIP_COST;
    const volatility = stocks.find((i) => i.symbol === symbol)?.volatility ?? 0.01;
    return round(net / (volatility * Math.sqrt(horizon)));
  }
}

/** The first limit that a stock fails. */
function failedLimit(
  made: Pick<ForecastView, "expected_return" | "probability" | "probability_loss">,
  turnover: number,
): string | null {
  const { expected_return: expected, probability, probability_loss } = made;
  const up = expected >= 0;
  // A fall is only worth reporting when it is larger than the cost of acting on it.
  const net = up ? expected - ROUND_TRIP_COST : expected + ROUND_TRIP_COST;
  if (turnover < MIN_TURNOVER) return "low_liquidity";
  if (up ? net < MIN_NET_RETURN : net > -MIN_NET_RETURN) return "return_too_small_after_costs";
  if (up ? probability < BULLISH_MIN_PROB : probability > BEARISH_MAX_PROB) {
    return "direction_unclear";
  }
  return up && probability_loss > BULLISH_MAX_PROB_LOSS ? "loss_risk_too_high" : null;
}

function calibration(
  finished: readonly { probability: number; gained: boolean }[],
): CalibrationGroup[] {
  return Array.from({ length: 10 }, (_, tenth) => {
    const group = finished.filter(
      ({ probability }) => Math.min(9, Math.floor(probability * 10)) === tenth,
    );
    const hits = group.filter(({ gained }) => gained).length;
    if (!group.length) return null;
    const [gain_low, gain_high] = shareRange(hits, group.length);
    return {
      low: tenth / 10,
      high: (tenth + 1) / 10,
      forecasts: group.length,
      mean_probability: group.reduce((sum, one) => sum + one.probability, 0) / group.length,
      gain_share: hits / group.length,
      gain_low,
      gain_high,
    };
  }).filter((group) => group !== null);
}
