import type { AccountSnapshot, RiskData } from "@/api/types";
import { formatInr, formatMoney, formatPercent, formatQuantity } from "@/lib/format";
import { currencyOf, labelOf } from "@/lib/instrument";
import { isWaiting } from "@/lib/order-words";
import { rupeesFor, wholeEquity } from "@/lib/purse";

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

type Known = Pick<AccountSnapshot, "cash" | "equity" | "total" | "positions" | "orders" | "limits">;

const share = (part: number, whole: number) =>
  formatPercent(percentOf(part, whole), { signed: false });
const percentLimit = (value: number) => `${formatQuantity(value)}%`;

/**
 * What is in each stock, in paise or cents of its own currency: what is held and what waiting buys will
 * add, as the backend counts.
 */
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
 * What the order would do to the limits that depend on its size, at `price` in the share's currency.
 * This helps the person decide and allows nothing: the backend checks every limit again, with charges.
 * The limits are in rupees. Only those without money in them are left while there is no rate.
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
  const currency = currencyOf(symbol);
  const rate = rupeesFor(account, currency);
  const cost = quantity * toPaise(price);
  const value = Math.round(cost * (rate ?? 0));
  const before = committed(account, priceOf);
  // With two currencies the backend's own total counts, because nothing here adds them up.
  const equity = account.total
    ? toPaise(wholeEquity(account))
    : account.positions.reduce(
        (sum, item) => sum + item.quantity * toPaise(priceOf(item.symbol) ?? item.last_price),
        toPaise(account.cash),
      );
  const stock = Math.round((before.get(symbol) ?? 0) * (rate ?? 0));
  const stockAfter = side === "BUY" ? stock + value : Math.max(0, stock - value);
  // The account names only a few of its limits. The rest are in the risk view.
  const gross = risk?.limits.find(({ name }) => name === "max_gross_exposure_pct");
  const all = account.total
    ? (Number(gross?.used ?? 0) * equity) / 100
    : [...before.values()].reduce((sum, item) => sum + item, 0);
  const allAfter = all - stock + stockAfter;
  const count = before.size;
  const isNew = side === "BUY" && !before.has(symbol);
  const held = account.positions.find((item) => item.symbol === symbol);
  const isLast = side === "SELL" && held?.quantity === quantity && stockAfter === 0;
  const countAfter = count + (isNew ? 1 : 0) - (isLast ? 1 : 0);
  // A sell only ever makes these smaller, so it can't be what goes over a limit.
  const tooMuch = (part: number, percent: number) =>
    side === "BUY" && part * 100 > equity * percent;

  const inRupees = formatInr(toRupees(value));
  const ofMoney: LimitEffect[] = [
    {
      name: "Value of this order",
      before: null,
      after:
        currency === "INR"
          ? inRupees
          : `${formatMoney(toRupees(cost), currency)}, about ${inRupees}`,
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
  if (gross) {
    ofMoney.push({
      name: "All stocks, of equity",
      before: share(all, equity),
      after: share(allAfter, equity),
      limit: percentLimit(Number(gross.limit)),
      over: tooMuch(allAfter, Number(gross.limit)),
    });
  }
  const stocks: LimitEffect = {
    name: "Stocks held",
    before: formatQuantity(count),
    after: formatQuantity(countAfter),
    limit: formatQuantity(limits.max_open_positions),
    over: isNew && countAfter > limits.max_open_positions,
  };
  return rate === null ? [stocks] : [...ofMoney, stocks];
}
