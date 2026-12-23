import { exchangeOf } from "@/lib/instrument";
import type { Side } from "../../types";
import { chargesInPaise } from "../charges";
import { isoDate } from "../market/session";
import type { AccountState, StoredOrder } from "./state";

/** What the account needs to know about the market. Prices in paise. */
export interface PriceSource {
  readonly session: number;
  has(symbol: string): boolean;
  last(symbol: string): number;
  previousClose(symbol: string): number;
  /** Completed sessions, oldest first. */
  readonly days: ArrayLike<number>;
  /** The close of one of `days`. */
  closeOn(symbol: string, day: number): number;
}

export const isWaiting = (order: StoredOrder): boolean => order.status === "OPEN";

export const holdingOf = (state: AccountState, symbol: string) =>
  state.holdings.find((holding) => holding.symbol === symbol);

const chargesOn = (symbol: string, side: Side, value: number, session: number): number =>
  chargesInPaise({ side, value, exchange: exchangeOf(symbol), date: isoDate(session) });

export const costToBuy = (
  symbol: string,
  price: number,
  quantity: number,
  session: number,
): number => price * quantity + chargesOn(symbol, "BUY", price * quantity, session);

/** The most a waiting order is expected to trade at. */
export const waitingPrice = (order: StoredOrder): number => order.price ?? order.trigger ?? 0;

/** Cash that no other waiting buy order has a claim on. */
export function freeCash(state: AccountState, session: number, except?: StoredOrder): number {
  return state.orders.reduce(
    (cash, order) =>
      isWaiting(order) && order.side === "BUY" && order !== except
        ? cash - costToBuy(order.symbol, waitingPrice(order), order.quantity, session)
        : cash,
    state.cash,
  );
}

/** Shares that have settled and that no waiting sell order has a claim on. */
export function sellable(state: AccountState, symbol: string, session: number): number {
  const holding = holdingOf(state, symbol);
  if (!holding) return 0;
  const unsettled = holding.boughtSession === session ? holding.boughtQuantity : 0;
  const reserved = state.orders.reduce(
    (sum, order) =>
      isWaiting(order) && order.side === "SELL" && order.symbol === symbol
        ? sum + order.quantity
        : sum,
    0,
  );
  return Math.max(0, holding.quantity - unsettled - reserved);
}

export function equityAt(state: AccountState, price: (symbol: string) => number): number {
  return state.holdings.reduce(
    (sum, holding) => sum + holding.quantity * price(holding.symbol),
    state.cash,
  );
}

/** Notes the equity at each close since the last one noted. Call before anything trades after them. */
export function recordCloses(state: AccountState, prices: PriceSource): void {
  const closes = (state.closes ??= []);
  const known = closes.at(-1)?.session ?? state.dayStart.session - 1;
  for (const day of Array.from(prices.days)) {
    if (day <= known) continue;
    closes.push({
      session: day,
      equity: equityAt(state, (symbol) => prices.closeOn(symbol, day)),
    });
  }
}

/** Holdings plus waiting buys, by stock: what the limits on size count. */
export function committedTo(
  state: AccountState,
  price: (symbol: string) => number,
): Map<string, number> {
  const worth = new Map(
    state.holdings.map(({ symbol, quantity }) => [symbol, quantity * price(symbol)]),
  );
  for (const order of state.orders) {
    if (!isWaiting(order) || order.side !== "BUY") continue;
    const value = waitingPrice(order) * order.quantity;
    worth.set(order.symbol, (worth.get(order.symbol) ?? 0) + value);
  }
  return worth;
}

/** Moves cash and shares for a whole fill, and returns the charges. */
export function applyFill(
  state: AccountState,
  fill: { symbol: string; side: Side; quantity: number; price: number },
  session: number,
): number {
  const { symbol, side, quantity, price } = fill;
  const value = quantity * price;
  const charges = chargesOn(symbol, side, value, session);
  const holding = holdingOf(state, symbol);
  state.charges += charges;

  if (side === "BUY") {
    state.cash -= value + charges;
    if (!holding) {
      state.holdings.push({
        symbol,
        quantity,
        cost: value,
        boughtSession: session,
        boughtQuantity: quantity,
      });
      return charges;
    }
    holding.boughtQuantity =
      (holding.boughtSession === session ? holding.boughtQuantity : 0) + quantity;
    holding.boughtSession = session;
    holding.quantity += quantity;
    holding.cost += value;
    return charges;
  }

  if (!holding || holding.quantity < quantity)
    throw new Error("Can't sell shares that are not held");
  const cost = Math.round((holding.cost * quantity) / holding.quantity);
  state.cash += value - charges;
  state.realised += value - cost;
  holding.quantity -= quantity;
  holding.cost -= cost;
  if (holding.quantity === 0) {
    state.holdings = state.holdings.filter((item) => item !== holding);
  }
  return charges;
}
