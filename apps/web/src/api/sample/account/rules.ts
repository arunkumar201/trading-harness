import type { OrderDraft } from "../../types";
import { formatInr, formatInrWhole, formatQuantity } from "@/lib/format";
import { exchangeOf, labelOf } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
import { isOnTick, tickSize } from "@/lib/tick";
import { toPaise, toRupees, withSlippage } from "../money";
import {
  costToBuy,
  equityAt,
  freeCash,
  holdingOf,
  isWaiting,
  sellable,
  waitingPrice,
  type PriceSource,
} from "./ledger";
import { LIMITS, type AccountState } from "./state";

type Order = OrderDraft["ticket"];

/** Why an order is refused, in words for the person who placed it. Null when it is fine. */
export function refusal(state: AccountState, ticket: Order, prices: PriceSource): string | null {
  return (
    malformed(ticket, prices) ??
    (state.kill.engaged
      ? "The kill switch is on, so no new order is accepted. Turn it off first."
      : null) ??
    (ticket.side === "SELL" ? cannotSell(state, ticket, prices) : cannotBuy(state, ticket, prices))
  );
}

function malformed(ticket: Order, prices: PriceSource): string | null {
  const { symbol, side, quantity, order_type: type } = ticket;
  const price = toNumber(ticket.price);
  const trigger = toNumber(ticket.trigger_price);
  if (!prices.has(symbol)) return `${labelOf(symbol)} is not in the sample market.`;
  if (!Number.isSafeInteger(quantity) || quantity <= 0) {
    return "Quantity must be a whole number of 1 or more.";
  }
  const needsPrice = type === "LIMIT" || type === "SL";
  const needsTrigger = type === "SL" || type === "SL-M";
  if (needsPrice && price === null) return `A ${type} order needs a price.`;
  if (!needsPrice && price !== null) return `A ${type} order can't have a limit price.`;
  if (needsTrigger && trigger === null) return `A ${type} order needs a trigger price.`;
  if (!needsTrigger && trigger !== null) return `A ${type} order can't have a trigger price.`;
  const step = tickSize(toRupees(prices.last(symbol)), exchangeOf(symbol));
  for (const value of [price, trigger]) {
    if (value === null) continue;
    if (!Number.isFinite(value) || value <= 0) return "Prices must be more than zero.";
    if (!isOnTick(value, step)) return `Prices must be in steps of ₹${step.toFixed(2)}.`;
  }
  if (trigger === null) return null;

  const buy = side === "BUY";
  const last = toRupees(prices.last(symbol));
  if (buy ? trigger <= last : trigger >= last) {
    return `The trigger for a ${buy ? "buy must be above" : "sell must be below"} the last price of ${formatInr(last)}.`;
  }
  if (price !== null && (buy ? price < trigger : price > trigger)) {
    return `The limit price for a ${buy ? "buy can't be below" : "sell can't be above"} the trigger price.`;
  }
  return null;
}

/** The price used for the checks: the limit or trigger, or what a market order would get now. */
export function referencePrice(ticket: Order, prices: PriceSource): number {
  const own = toNumber(ticket.price ?? ticket.trigger_price);
  return own === null ? withSlippage(prices.last(ticket.symbol), ticket.side) : toPaise(own);
}

function tooLarge(value: number): string | null {
  if (value <= LIMITS.max_order_value * 100) return null;
  return `This order is worth ${formatInrWhole(toRupees(value))}. The limit for one order is ${formatInrWhole(LIMITS.max_order_value)}.`;
}

function cannotSell(state: AccountState, ticket: Order, prices: PriceSource): string | null {
  const { symbol, quantity } = ticket;
  const holding = holdingOf(state, symbol);
  if (!holding) {
    return `You hold no ${labelOf(symbol)}. Delivery orders can't sell shares you don't have.`;
  }
  const free = sellable(state, symbol, prices.session);
  if (quantity > holding.quantity) {
    return `You hold ${formatQuantity(holding.quantity)} ${labelOf(symbol)}, so you can't sell ${formatQuantity(quantity)}.`;
  }
  if (quantity > free) {
    return `Only ${formatQuantity(free)} ${labelOf(symbol)} can be sold now. The rest were bought today and settle in the next session, or are held for another sell order.`;
  }
  return tooLarge(referencePrice(ticket, prices) * quantity);
}

function cannotBuy(state: AccountState, ticket: Order, prices: PriceSource): string | null {
  const { symbol, quantity } = ticket;
  const price = referencePrice(ticket, prices);
  const value = price * quantity;
  const large = tooLarge(value);
  if (large) return large;

  const waitingBuys = state.orders.filter((order) => isWaiting(order) && order.side === "BUY");
  const names = new Set([
    ...state.holdings.map((holding) => holding.symbol),
    ...waitingBuys.map((order) => order.symbol),
  ]);
  if (!names.has(symbol) && names.size >= LIMITS.max_open_positions) {
    return `You already have ${LIMITS.max_open_positions} positions or waiting buys, which is the limit.`;
  }

  const held = (holdingOf(state, symbol)?.quantity ?? 0) * prices.last(symbol);
  const waiting = waitingBuys
    .filter((order) => order.symbol === symbol)
    .reduce((sum, order) => sum + waitingPrice(order) * order.quantity, 0);
  const equity = equityAt(state, (name) => prices.last(name));
  if ((held + waiting + value) * 100 > equity * LIMITS.max_position_pct) {
    return `This would put more than ${LIMITS.max_position_pct}% of the account in ${labelOf(symbol)}.`;
  }

  const free = freeCash(state, prices.session);
  const needed = costToBuy(symbol, price, quantity, prices.session);
  if (needed > free) {
    return `This needs ${formatInr(toRupees(needed))} with charges. You have ${formatInr(toRupees(Math.max(0, free)))} free.`;
  }
  return null;
}
