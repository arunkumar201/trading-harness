import type { Metric, PaperPerformance } from "../../types";
import { maxDrawdown, sharpe, volatility } from "../backtest/metrics";
import { isoDate } from "../market/session";
import { SAMPLE_SOURCE } from "../meta";
import { at, toMoney } from "../money";
import { equityAt, type PriceSource } from "./ledger";
import type { AccountState } from "./state";

/** Fewer sessions than this say nothing about risk, as in the backend. */
const RISK_SESSIONS = 21;

/** The equity noted at each close, then what the account is worth now, beside the sample index. */
export function performanceView(
  state: AccountState,
  prices: PriceSource,
  index: readonly { date: string; value: number }[],
): PaperPerformance {
  const now = {
    session: prices.session,
    equity: equityAt(state, (symbol) => prices.last(symbol)),
  };
  const days = [...(state.closes ?? []), now];
  const levels = new Map(index.map(({ date, value }) => [date, value]));
  const base = levels.get(isoDate(days[0]?.session ?? now.session));
  const points = days.map(({ session, equity }) => {
    const date = isoDate(session);
    const level = levels.get(date);
    return {
      date,
      equity: toMoney(equity),
      benchmark: base && level ? (100 * level) / base : null,
    };
  });

  const equity = days.map((day) => day.equity);
  const [start, later] = [at(equity, 0), equity.slice(1)];
  const have = points.length;
  const total = needs(2, have) ?? found(now.equity / start - 1);
  const last = points.at(-1)?.benchmark ?? null;
  const market =
    needs(2, have) ??
    (last === null
      ? missing("There are no prices for the first or last session.")
      : found(last / 100 - 1));
  const risk = needs(RISK_SESSIONS, have) ?? found(volatility(later, start));
  return {
    since: isoDate(days[0]?.session ?? now.session),
    as_of: isoDate(now.session),
    sessions: have,
    points,
    total_return: total,
    max_drawdown: needs(2, have) ?? found(maxDrawdown(later, start)),
    volatility: risk,
    sharpe:
      risk.value === 0
        ? missing("The equity didn't move, so there is no risk to divide by.")
        : (needs(RISK_SESSIONS, have) ?? found(sharpe(later, start))),
    benchmark: {
      name: "Equal weight of every sample stock",
      note: "Simulated prices, without charges.",
      total_return: market,
    },
    excess_return:
      total.value === null || market.value === null
        ? missing(total.reason ?? market.reason ?? "")
        : found(total.value - market.value),
    source: SAMPLE_SOURCE,
    synthetic: true,
  };
}

const found = (value: number): Metric => ({ value, reason: null });
const missing = (reason: string): Metric => ({ value: null, reason });

const needs = (sessions: number, have: number): Metric | null =>
  have >= sessions
    ? null
    : missing(`Needs ${sessions} sessions, and there ${have === 1 ? "is" : "are"} ${have}.`);
