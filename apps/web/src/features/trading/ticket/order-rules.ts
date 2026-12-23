import type { AccountSnapshot } from "@/api/types";
import { formatInr, formatQuantity } from "@/lib/format";
import { exchangeOf, labelOf } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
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

/** Cash that waiting buy orders will need. It is still part of the account's cash. */
export function heldCash({ orders }: Pick<AccountSnapshot, "orders">): number {
  let held = 0;
  for (const order of orders) {
    if (order.side !== "BUY" || (order.status !== "OPEN" && order.status !== "PARTIAL")) continue;
    held +=
      (order.quantity - order.filled_quantity) *
      toNumber(order.price ?? order.trigger_price ?? "0");
  }
  return held;
}

export const freeCash = (account: AccountSnapshot): number =>
  Math.max(0, toNumber(account.cash) - heldCash(account));

/** The most shares cash and limits allow at `price`. */
export function maxBuyQuantity(account: AccountSnapshot, symbol: string, price: number): number {
  const { limits } = account;
  const held = account.positions.find((position) => position.symbol === symbol);
  const waiting = heldCash({ orders: account.orders.filter((order) => order.symbol === symbol) });
  const room =
    (toNumber(account.equity) * limits.max_position_pct) / 100 -
    toNumber(held?.market_value ?? "0") -
    waiting;
  const budget = Math.min(freeCash(account), toNumber(limits.max_order_value), room);
  return Math.max(0, Math.floor(budget / (price * HEADROOM)));
}

/** A copy of the backend's rules, so a mistake shows next to its field. The backend still decides. */
export function validate(
  symbol: string,
  draft: Draft,
  account: AccountSnapshot,
  last: number | null,
): FieldErrors {
  const order = toOrder(symbol, draft);
  const limit = toNumber(order.price);
  const trigger = toNumber(order.trigger_price);
  const errors: FieldErrors = {};
  // Without a live price, the order's own price says which band it is in.
  const step = tickSize(last ?? limit ?? trigger, exchangeOf(symbol));

  if (needsPrice(draft.type)) {
    const problem = priceProblem(limit, "limit price", step);
    if (problem) errors.price = problem;
  }
  if (needsTrigger(draft.type)) {
    const problem = priceProblem(trigger, "trigger price", step);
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

  const problem = quantityProblem(order, account, last);
  if (problem) errors.quantity = problem;
  return errors;
}

function priceProblem(price: number | null, name: string, step: number): string | null {
  if (price === null) return `Enter a ${name}.`;
  return isOnTick(price, step) ? null : `Prices move in steps of ₹${step.toFixed(2)}.`;
}

function quantityProblem(
  order: OrderFields,
  account: AccountSnapshot,
  last: number | null,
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
  if (value > toNumber(most)) {
    return `This order is worth ${formatInr(value)}. The limit for one order is ${formatInr(most)}.`;
  }
  const cash = freeCash(account);
  if (order.side === "BUY" && value > cash) {
    return `This order needs ${formatInr(value)}. You have ${formatInr(cash)} free.`;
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
  if (sellable === 0) {
    return "You bought these shares today. You can sell them from the next session (T+1).";
  }
  return `You can sell ${formatQuantity(sellable)} today. The rest were bought today and can be sold from the next session (T+1).`;
}
