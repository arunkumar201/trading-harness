import type { SampleMarket } from "../market/market";
import { openTime } from "../market/session";
import { at, withSlippage } from "../money";
import { applyFill, equityAt, recordCloses } from "./ledger";
import { STARTING_CASH, type AccountState } from "./state";

const OPENING = ["HDFCBANK", "TCS", "ITC"];
const OPENING_VALUE = 12_000_000;
const SESSIONS_AGO = 6;
const MINUTES_AFTER_OPEN = 50;

/**
 * A new account with three positions from an earlier session. Shares bought in a session can't be
 * sold in it, so without these a first visit could not try selling.
 */
export function openAccount(market: SampleMarket, seed: number): AccountState {
  const state: AccountState = {
    seed,
    cash: STARTING_CASH,
    realised: 0,
    charges: 0,
    holdings: [],
    orders: [],
    nextOrder: 1,
    kill: { engaged: false, reason: null },
    dayStart: { session: 0, equity: STARTING_CASH },
    closes: [
      {
        session: at(market.days, market.days.length - SESSIONS_AGO - 1),
        equity: STARTING_CASH,
      },
    ],
  };
  OPENING.forEach((symbol, i) => {
    const index = market.days.length - SESSIONS_AGO + i;
    const day = at(market.days, index);
    const last = at(market.minutesOf(symbol, index).close, MINUTES_AFTER_OPEN);
    const price = withSlippage(last, "BUY");
    const quantity = Math.max(1, Math.floor(OPENING_VALUE / price));
    const charges = applyFill(state, { symbol, side: "BUY", quantity, price }, day);
    const placedAt = new Date((openTime(day) + MINUTES_AFTER_OPEN * 60 + 30) * 1000).toISOString();
    state.orders.unshift({
      id: `S-${state.nextOrder}`,
      clientOrderId: `opening-${symbol}`,
      symbol,
      side: "BUY",
      quantity,
      filled: quantity,
      type: "MARKET",
      price: null,
      trigger: null,
      triggered: false,
      status: "COMPLETE",
      averagePrice: price,
      charges,
      reason: null,
      placedAt,
      filledAt: placedAt,
    });
    state.nextOrder += 1;
    state.closes?.push({
      session: day,
      equity: equityAt(state, (held) => market.closeOn(held, day)),
    });
  });
  recordCloses(state, market);
  state.dayStart = {
    session: market.session,
    equity: equityAt(state, (symbol) => market.previousClose(symbol)),
  };
  return state;
}
