import type { MarketRegime } from "../../types";
import { deviation } from "../backtest/metrics";
import { at } from "../money";

const TREND_SESSIONS = 100;
const VOLATILITY_SESSIONS = 20;
const TREND_BAND = 0.02;
const VOLATILE_RATIO = 1.5;

type Figures = Omit<MarketRegime, "index" | "members" | "meta">;

/** The backend's fixed rules (harness.regime), on the levels of an index, oldest first. */
export function regimeOf(levels: readonly number[]): Figures {
  const sessions = levels.length;
  if (sessions < TREND_SESSIONS) {
    return {
      state: "unknown",
      trend_pct: null,
      volatility_pct: null,
      usual_volatility_pct: null,
      volatility_ratio: null,
      sessions,
    };
  }
  const recent = levels.slice(-TREND_SESSIONS);
  const average = recent.reduce((sum, level) => sum + level, 0) / TREND_SESSIONS;
  const trend = at(levels, sessions - 1) / average - 1;

  const moves = levels.slice(1).map((level, i) => level / at(levels, i) - 1);
  const spreads = moves
    .slice(VOLATILITY_SESSIONS - 1)
    .map((_, i) => deviation(moves.slice(i, i + VOLATILITY_SESSIONS)));
  const volatility = at(spreads, spreads.length - 1);
  const usual = median(spreads);

  return {
    state: stateOf(trend, volatility, usual),
    trend_pct: trend * 100,
    volatility_pct: volatility * 100,
    usual_volatility_pct: usual * 100,
    volatility_ratio: usual > 0 ? volatility / usual : null,
    sessions,
  };
}

/** Volatile comes first: a trend is least reliable then. */
function stateOf(trend: number, volatility: number, usual: number): MarketRegime["state"] {
  if (volatility > 0 && volatility >= VOLATILE_RATIO * usual) return "volatile";
  if (trend > TREND_BAND) return "bullish";
  if (trend < -TREND_BAND) return "bearish";
  return "sideways";
}

function median(values: readonly number[]): number {
  const sorted = values.toSorted((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? at(sorted, middle) : (at(sorted, middle - 1) + at(sorted, middle)) / 2;
}
