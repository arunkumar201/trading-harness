import type { AccountSnapshot, RiskData } from "@/api/types";
import { formatInr, formatPercent, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { isWaiting } from "@/lib/order-words";

import { percentOf, toPaise, toRupees } from "../account/paise";
import type { OrderFields } from "./draft";
import type { PriceOf } from "./order-rules";

/** One limit before and after the order fills. */
export interface LimitEffect {
  name: string;
  /** Null for a limit on each single order. */
  before: string | null;
  after: string;
  limit: string;
  over: boolean;
}

type Known = Pick<AccountSnapshot, "cash" | "positions" | "orders" | "limits">;

const share = (part: number, whole: number) =>
  formatPercent(percentOf(part, whole), { signed: false });
const percentLimit = (value: number) => `${formatQuantity(value)}%`;

/** Rupees in each stock, in paise: what is held and what waiting buys will add, as the backend counts. */
function committed({ positions, orders }: Known, priceOf: PriceOf): Map<string, number> {
  const worth = new Map<string, number>();
  for (const { symbol, quantity, last_price } of positions) {
    worth.set(symbol, quantity * toPaise(priceOf(symbol) ?? last_price));
  }
  for (const order of orders) {
    if (order.side !== "BUY" || !isWaiting(order.status)) continue;
    const price = order.price ?? order.trigger_price ?? priceOf(order.symbol) ?? 0;
    const value = (order.quantity - order.filled_quantity) * toPaise(price);
    worth.set(order.symbol, (worth.get(order.symbol) ?? 0) + value);
  }
  return worth;
}

/**
 * What the order would do to the limits that depend on its size, at `price` in rupees. This helps the
 * person decide and allows nothing: the backend checks every limit again, with charges.
 */
export function limitEffects(
  order: Pick<OrderFields, "symbol" | "side" | "quantity">,
  account: Known,
  risk: Pick<RiskData, "limits"> | undefined,
  price: number,
  priceOf: PriceOf,
): LimitEffect[] {
  const { symbol, side, quantity } = order;
  const { limits } = account;
  const value = quantity * toPaise(price);
  const before = committed(account, priceOf);
  const equity = account.positions.reduce(
    (sum, item) => sum + item.quantity * toPaise(priceOf(item.symbol) ?? item.last_price),
    toPaise(account.cash),
  );
  const stock = before.get(symbol) ?? 0;
  const stockAfter = side === "BUY" ? stock + value : Math.max(0, stock - value);
  const all = [...before.values()].reduce((sum, item) => sum + item, 0);
  const allAfter = all - stock + stockAfter;
  const count = before.size;
  const isNew = side === "BUY" && !before.has(symbol);
  const held = account.positions.find((item) => item.symbol === symbol);
  const isLast = side === "SELL" && held?.quantity === quantity && stockAfter === 0;
  const countAfter = count + (isNew ? 1 : 0) - (isLast ? 1 : 0);
  // A sell only ever makes these smaller, so it can't be what goes over a limit.
  const tooMuch = (part: number, percent: number) =>
    side === "BUY" && part * 100 > equity * percent;

  const effects: LimitEffect[] = [
    {
      name: "Value of this order",
      before: null,
      after: formatInr(toRupees(value)),
      limit: formatInr(limits.max_order_value),
      over: value > toPaise(limits.max_order_value),
    },
    {
      name: `${labelOf(symbol)}, of equity`,
      before: share(stock, equity),
      after: share(stockAfter, equity),
      limit: percentLimit(limits.max_position_pct),
      over: tooMuch(stockAfter, limits.max_position_pct),
    },
  ];
  // The account names only a few of its limits. The rest are in the risk view.
  const gross = risk?.limits.find(({ name }) => name === "max_gross_exposure_pct");
  if (gross) {
    effects.push({
      name: "All stocks, of equity",
      before: share(all, equity),
      after: share(allAfter, equity),
      limit: percentLimit(Number(gross.limit)),
      over: tooMuch(allAfter, Number(gross.limit)),
    });
  }
  effects.push({
    name: "Stocks held",
    before: formatQuantity(count),
    after: formatQuantity(countAfter),
    limit: formatQuantity(limits.max_open_positions),
    over: isNew && countAfter > limits.max_open_positions,
  });
  return effects;
}
