import type { AccountSnapshot, OrderView } from "@/api/types";
import { currencySign, formatInr, formatMoney, formatQuantity } from "@/lib/format";
import { currencyOf, exchangeOf, labelOf } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
import { isWaiting } from "@/lib/order-words";
import { purseOf, rupeesFor, wholeEquity } from "@/lib/purse";
import { isOnTick, tickSize } from "@/lib/tick";

import { needsPrice, needsTrigger, type Draft, type OrderFields, toOrder } from "./draft";

export type Field = "quantity" | "price" | "trigger";
export type FieldErrors = Partial<Record<Field, string>>;

type PricedOrder = Pick<OrderFields, "order_type" | "price" | "trigger_price">;

/** Left over for charges and for the price moving before the order fills. */
const HEADROOM = 1.005;

/** The price used to work out what an order is worth before it fills. */
export function referencePrice(order: PricedOrder, last: number | null): number | null {
  const own = toNumber(order.price ?? order.trigger_price);
  return own ?? (order.order_type === "MARKET" ? last : null);
}

/** The price of a stock now, or null. A waiting market order has no price of its own. */
export type PriceOf = (symbol: string) => number | null;
const noPrice: PriceOf = () => null;

const remaining = (order: OrderView): number => order.quantity - order.filled_quantity;

/**
 * Cash that waiting buy orders will need. It is still part of the account's cash. All of them have to
 * be in one currency: see `purseOf`.
 */
export function heldCash(
  { orders }: Pick<AccountSnapshot, "orders">,
  priceOf: PriceOf = noPrice,
): number {
  let held = 0;
  for (const order of orders) {
    if (order.side !== "BUY" || !isWaiting(order.status)) continue;
    const own = order.price ?? order.trigger_price;
    held += remaining(order) * (own === null ? (priceOf(order.symbol) ?? 0) : toNumber(own));
  }
  return held;
}

export const freeCash = (account: AccountSnapshot, priceOf: PriceOf = noPrice): number =>
  Math.max(0, toNumber(account.cash) - heldCash(account, priceOf));

/** The most shares cash and limits allow at `price`, which is in the share's own currency. */
export function maxBuyQuantity(
  account: AccountSnapshot,
  symbol: string,
  price: number,
  priceOf: PriceOf = noPrice,
): number {
  const { limits } = account;
  const currency = currencyOf(symbol);
  const purse = purseOf(account, currency);
  // The limits are in rupees. Without a rate the backend takes no order at all.
  const rate = rupeesFor(account, currency);
  if (rate === null) return 0;
  const held = account.positions.find((position) => position.symbol === symbol);
  const sameStock = account.orders.filter((order) => order.symbol === symbol);
  const waiting = heldCash({ orders: sameStock }, priceOf);
  const room =
    (toNumber(wholeEquity(account)) * limits.max_position_pct) / 100 / rate -
    toNumber(held?.market_value ?? "0") -
    waiting;
  const budget = Math.min(freeCash(purse, priceOf), toNumber(limits.max_order_value) / rate, room);
  return Math.max(0, Math.floor(budget / (price * HEADROOM)));
}

/** A copy of the backend's rules, so a mistake shows next to its field. The backend still decides. */
export function validate(
  symbol: string,
  draft: Draft,
  account: AccountSnapshot,
  last: number | null,
  priceOf: PriceOf = noPrice,
): FieldErrors {
  const order = toOrder(symbol, draft);
  const limit = toNumber(order.price);
  const trigger = toNumber(order.trigger_price);
  const errors: FieldErrors = {};
  // Without a live price, the order's own price says which band it is in.
  const least = toNumber(account.limits.tick_size);
  const step = tickSize(last ?? limit ?? trigger, exchangeOf(symbol), least);

  const sign = currencySign(currencyOf(symbol));

  if (needsPrice(draft.type)) {
    const problem = priceProblem(limit, "limit price", step, sign);
    if (problem) errors.price = problem;
  }
  if (needsTrigger(draft.type)) {
    const problem = priceProblem(trigger, "trigger price", step, sign);
    if (problem) errors.trigger = problem;
  }
  if (order.order_type === "SL" && !errors.price && !errors.trigger) {
    if (order.side === "BUY" && (limit ?? 0) < (trigger ?? 0)) {
      errors.price = "To buy, the limit price must be the same as the trigger price or higher.";
    }
    if (order.side === "SELL" && (limit ?? 0) > (trigger ?? 0)) {
      errors.price = "To sell, the limit price must be the same as the trigger price or lower.";
    }
  }

  const problem = quantityProblem(order, account, last, priceOf);
  if (problem) errors.quantity = problem;
  return errors;
}

function priceProblem(
  price: number | null,
  name: string,
  step: number,
  sign: string,
): string | null {
  if (price === null) return `Enter a ${name}.`;
  return isOnTick(price, step) ? null : `Prices move in steps of ${sign}${step.toFixed(2)}.`;
}

function quantityProblem(
  order: OrderFields,
  account: AccountSnapshot,
  last: number | null,
  priceOf: PriceOf,
): string | null {
  if (!order.quantity) return "Enter a whole number of shares, 1 or more.";
  if (order.side === "SELL") {
    const problem = sellProblem(order, account);
    if (problem) return problem;
  }
  const price = referencePrice(order, last);
  if (price === null) return null;
  const value = price * order.quantity;
  const { max_order_value: most } = account.limits;
  const currency = currencyOf(order.symbol);
  const rupees = value * (rupeesFor(account, currency) ?? 0);
  if (rupees > toNumber(most)) {
    const inRupees = currency === "INR" ? "" : `, about ${formatInr(rupees)}`;
    return `This order is worth ${formatMoney(value, currency)}${inRupees}. The limit for one order is ${formatInr(most)}.`;
  }
  const cash = freeCash(purseOf(account, currency), priceOf);
  if (order.side === "BUY" && value > cash) {
    return `This order needs ${formatMoney(value, currency)}. You have ${formatMoney(cash, currency)} free.`;
  }
  return null;
}

function sellProblem(order: OrderFields, account: AccountSnapshot): string | null {
  const position = account.positions.find((item) => item.symbol === order.symbol);
  if (!position?.quantity) {
    return `You hold no ${labelOf(order.symbol)}. You can only sell shares you own (no short selling).`;
  }
  const { quantity, sellable_quantity: sellable } = position;
  if (order.quantity > quantity) {
    return `You hold ${formatQuantity(quantity)}. You can only sell shares you own (no short selling).`;
  }
  if (order.quantity <= sellable) return null;
  const promised = account.orders
    .filter(({ symbol, side, status }) => {
      return symbol === order.symbol && side === "SELL" && isWaiting(status);
    })
    .reduce((sum, item) => sum + remaining(item), 0);
  if (promised > 0) {
    const today = quantity - sellable - promised;
    const others = today > 0 ? ` ${formatQuantity(today)} were bought today (T+1).` : "";
    return `You can sell ${formatQuantity(sellable)} now. ${formatQuantity(promised)} are in waiting sell orders.${others}`;
  }
  if (sellable === 0) {
    return "You bought these shares today. You can sell them from the next session (T+1).";
  }
  return `You can sell ${formatQuantity(sellable)} today. The rest were bought today and can be sold from the next session (T+1).`;
}
