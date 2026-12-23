import { toInstrumentId, toKey } from "@/lib/instrument";

import { ApiError } from "../../client";
import type { ToolResult } from "../../types";
import type { SampleMarket } from "../market/market";
import { createRandom } from "../market/random";
import { isoDate } from "../market/session";
import { at, toRupees } from "../money";

/**
 * Forecasts in the shape of packages/prediction. The numbers are drawn at random from the seed and
 * know nothing about where the sample prices go, so the model is always experimental.
 */

const SPECS = [
  { horizon: 5, target: 0.03, loss: 0.03 },
  { horizon: 20, target: 0.08, loss: 0.06 },
] as const;
type Spec = (typeof SPECS)[number];

const ROUND_TRIP_COST = 0.0035;
const TURNOVER_SESSIONS = 20;
/** 16:00 IST, in milliseconds after midnight UTC. */
const MADE_AT = 10.5 * 3_600_000;

const SAMPLE_WARNING =
  "SAMPLE DATA: made from invented prices. It says nothing about real stocks. Do not trade on it.";
const EXPERIMENTAL_WARNING =
  "EXPERIMENTAL MODEL: this model has not passed its release checks. Do not rely on its forecasts.";
const NOT_APPROVED = "The model has not passed its release checks, so no stock is ranked.";

// The limits of the service's RankingPolicy.
const MIN_NET_RETURN = 0.005;
const BULLISH_MIN_PROB = 0.55;
const BEARISH_MAX_PROB = 0.45;
const BULLISH_MAX_PROB_LOSS = 0.5;
const MIN_TURNOVER = 2e7;

const round = (value: number, digits = 6): number => Number(value.toFixed(digits));
const chance = (value: number): number => round(Math.min(0.95, Math.max(0.05, value)), 4);

const modelId = (spec: Spec): string => `sample-random-h${spec.horizon}`;

type Forecast = ReturnType<typeof makeForecast>;

function makeForecast(market: SampleMarket, seed: number, symbol: string, spec: Spec) {
  const session = at(market.days, market.days.length - 1);
  const daily = market.daily(symbol);
  const last = daily.close.length - 1;
  const volatility = market.instruments.find((item) => item.symbol === symbol)?.volatility ?? 0.01;
  const random = createRandom(seed, "forecast", symbol, spec.horizon, session);
  const spread = volatility * Math.sqrt(spec.horizon);
  /** How far from nothing the forecast leans, in spreads. */
  const lean = random.gauss() * 0.4;
  const expected = round(lean * spread);
  const turnover = Array.from(
    { length: TURNOVER_SESSIONS },
    (_, i) => toRupees(at(daily.close, last - i)) * at(daily.volume, last - i),
  ).sort((a, b) => a - b);
  const touch = (level: number, way: 1 | -1) =>
    chance(Math.exp(-(level / spread) * 0.8) + way * lean * 0.2);
  const id = `${toKey(symbol)}-${spec.horizon}-${session}`.toLowerCase();
  return {
    schema_version: 1,
    forecast_id: `fc_sample-${id}`,
    instrument_id: toInstrumentId(symbol),
    as_of_session: isoDate(session),
    created_at: new Date(Date.parse(isoDate(session)) + MADE_AT).toISOString(),
    is_backfill: false,
    spec: { ...spec },
    expected_return: expected,
    prob_positive: chance(0.5 + lean * 0.35),
    prob_target: touch(spec.target, 1),
    prob_loss: touch(spec.loss, -1),
    round_trip_cost: ROUND_TRIP_COST,
    reference_close: toRupees(at(daily.close, last)),
    median_turnover: Math.round(at(turnover, TURNOVER_SESSIONS / 2)),
    daily_volatility: volatility,
    regime: "sample",
    model_id: modelId(spec),
    model_status: "experimental" as const,
    data_kind: "sample" as const,
    data_fingerprint: `sample-${seed}-${session}`,
    net_expected_return: round(expected - ROUND_TRIP_COST),
  };
}

/** The first limit a stock fails, or its side and score. */
function judge(forecast: Forecast): { failed: string } | { side: 1 | -1; score: number } {
  const { expected_return: expected, prob_positive, prob_loss, spec } = forecast;
  const up = expected >= 0;
  // A fall is only worth reporting when it is larger than the cost of acting on it.
  const net = up ? expected - ROUND_TRIP_COST : expected + ROUND_TRIP_COST;
  if (forecast.median_turnover < MIN_TURNOVER) return { failed: "low_liquidity" };
  if (up ? net < MIN_NET_RETURN : net > -MIN_NET_RETURN) {
    return { failed: "return_too_small_after_costs" };
  }
  if (up ? prob_positive < BULLISH_MIN_PROB : prob_positive > BEARISH_MAX_PROB) {
    return { failed: "direction_unclear" };
  }
  if (up && prob_loss > BULLISH_MAX_PROB_LOSS) return { failed: "loss_risk_too_high" };
  const score = net / (forecast.daily_volatility * Math.sqrt(spec.horizon));
  return { side: up ? 1 : -1, score: round(score) };
}

function rank(forecasts: Forecast[], allowExperimental: boolean, maxNames: number) {
  const rejected: Record<string, number> = {};
  const picked: { side: 1 | -1; score: number; forecast: Forecast }[] = [];
  if (allowExperimental) {
    for (const forecast of forecasts) {
      const verdict = judge(forecast);
      if ("failed" in verdict) rejected[verdict.failed] = (rejected[verdict.failed] ?? 0) + 1;
      else picked.push({ ...verdict, forecast });
    }
  } else {
    rejected["model_not_approved"] = forecasts.length;
  }
  const top = (side: 1 | -1) =>
    picked
      .filter((item) => item.side === side)
      .sort((a, b) => side * (b.score - a.score))
      .slice(0, maxNames)
      .map(({ score, forecast }, i) => ({ rank: i + 1, score, forecast }));
  const bullish = top(1);
  const bearish = top(-1);
  let note = NOT_APPROVED;
  if (allowExperimental) {
    note =
      bullish.length || bearish.length
        ? `${bullish.length} bullish and ${bearish.length} bearish of ${forecasts.length} stocks passed.`
        : "No stock passed the limits for this session.";
  }
  return { bullish, bearish, rejected, note };
}

const percent = (value: number): string => `${(value * 100).toFixed(1)}%`;

const result = (data: Record<string, unknown>, asOf: string | null, text: string): ToolResult => ({
  summary: `${SAMPLE_WARNING} ${EXPERIMENTAL_WARNING} ${text}`,
  data,
  source: "harness-prediction",
  as_of: asOf,
  synthetic: true,
});

const nothingSaved = (what: string): ApiError =>
  new ApiError("tool_error", `No sample ${what}.`, 400);

export function stockForecast(
  market: SampleMarket,
  seed: number,
  args: { instrument_id?: string; horizon?: number },
): ToolResult {
  const id = toInstrumentId(args.instrument_id ?? "");
  const symbol = toKey(id);
  const specs = SPECS.filter(({ horizon }) => (args.horizon ?? horizon) === horizon);
  if (!market.has(symbol) || !specs.length) {
    const horizon = args.horizon ? ` at horizon ${args.horizon}` : "";
    throw nothingSaved(`forecast is saved for ${id}${horizon}`);
  }
  const forecasts = specs.map((spec) => makeForecast(market, seed, symbol, spec));
  const text = forecasts.map(
    (forecast) =>
      `${id} over ${forecast.spec.horizon} sessions: expected return ` +
      `${percent(forecast.expected_return)} before costs of ${percent(forecast.round_trip_cost)}, ` +
      `${percent(forecast.prob_positive)} chance of a gain.`,
  );
  return result(
    { instrument_id: id, forecasts },
    forecasts[0]?.as_of_session ?? null,
    text.join(" "),
  );
}

export function stockRankings(
  market: SampleMarket,
  seed: number,
  args: { horizon?: number; allow_experimental?: boolean; max_names?: number },
): ToolResult {
  const spec = SPECS.find(({ horizon }) => horizon === args.horizon);
  if (!spec) throw nothingSaved(`forecasts are saved for horizon ${args.horizon}`);
  const forecasts = market.instruments.map(({ symbol }) =>
    makeForecast(market, seed, symbol, spec),
  );
  const ranking = rank(forecasts, args.allow_experimental ?? false, args.max_names ?? 10);
  const asOf = forecasts[0]?.as_of_session ?? null;
  return result(
    {
      model_id: forecasts[0]?.model_id,
      as_of_session: asOf,
      spec: { ...spec },
      ...ranking,
      considered: forecasts.length,
      data_kind: "sample",
      model_status: "experimental",
    },
    asOf,
    ranking.note,
  );
}

/** The random numbers are no model, so there is nothing to check but where the prices come from. */
export function predictionModels(args: { horizon?: number }): ToolResult {
  const models = SPECS.filter(({ horizon }) => (args.horizon ?? horizon) === horizon).map(
    (spec) => ({
      model_id: modelId(spec),
      checks_passed: 0,
      checks_total: 1,
      failed_checks: ["real_data"],
    }),
  );
  return result(
    { count: models.length, models },
    null,
    `${models.length} saved prediction models.`,
  );
}

/** Random numbers get no track record. */
export const forecastScorecard = (): ToolResult => ({
  summary: "No forecast has a result yet.",
  data: {
    scorecard: {
      overall: {
        total: 0,
        n: 0,
        unresolved: 0,
        pending: 0,
        late: 0,
        warnings: [],
        hit_rate: null,
        hit_rate_ci95: null,
        base_rate: null,
        brier_score: null,
        mean_net_return: null,
      },
    },
  },
  source: "harness-monitoring",
  as_of: null,
  synthetic: true,
});
