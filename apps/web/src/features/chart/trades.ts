import type { AccountSnapshot, BacktestTrade, Bar, Money, Side, Timeframe } from "@/api/types";
import { formatPrice, formatQuantity } from "@/lib/format";
import { toNumber } from "@/lib/money";

import { barTimeAt, isIntraday, istDay } from "./time";

export interface Trade {
  side: Side;
  quantity: number;
  placedAt: string;
  /** Null when the backend doesn't know it, as for orders from before it was kept. */
  filledAt: string | null;
  /** What the mark says in place of B or S. */
  label?: string;
}

export interface PriceLevel {
  id: string;
  kind: "position" | Side;
  price: number;
  title: string;
}

export interface PaperActivity {
  trades: Trade[];
  levels: PriceLevel[];
  /** The holding and each waiting order in words: a market order has no price to draw a line at. */
  notes: string[];
}

/** The buy and the sale of a backtest's trade. It fills at the close, 15:30 in India. */
export function backtestMarks({
  quantity,
  entry_day,
  exit_day,
}: Pick<BacktestTrade, "quantity" | "entry_day" | "exit_day">): Trade[] {
  const mark = (side: Side, label: string, day: string): Trade => {
    const at = `${day}T15:30:00+05:30`;
    return { side, label, quantity, placedAt: at, filledAt: at };
  };
  return [
    mark("BUY", "Entry", entry_day),
    ...(exit_day === null ? [] : [mark("SELL", "Exit", exit_day)]),
  ];
}

export interface TradeMarker {
  time: number;
  side: Side;
  text: string;
}

/** What the paper account holds that belongs on this symbol's chart. */
export function paperActivity(account: AccountSnapshot, symbol: string): PaperActivity {
  const orders = account.orders.filter((order) => order.symbol === symbol);
  const trades = orders
    // Any status: an order can fill in part and then wait, or be cancelled.
    .filter((order) => order.filled_quantity > 0)
    .map((order) => ({
      side: order.side,
      quantity: order.filled_quantity,
      placedAt: order.placed_at,
      filledAt: order.filled_at,
    }));

  const levels: PriceLevel[] = [];
  const notes: string[] = [];
  const position = account.positions.find((item) => item.symbol === symbol);
  if (position && position.quantity !== 0) {
    levels.push({
      id: "position",
      kind: "position",
      price: toNumber(position.average_price),
      title: `Avg ${formatQuantity(position.quantity)}`,
    });
    notes.push(
      `Holding ${formatQuantity(position.quantity)} at ${formatPrice(position.average_price)}`,
    );
  }
  for (const order of orders) {
    if (order.status !== "OPEN" && order.status !== "PARTIAL") continue;
    const left = formatQuantity(order.quantity - order.filled_quantity);
    const name = `${order.side === "BUY" ? "Buy" : "Sell"} ${left}`;
    const add = (part: string, amount: Money | null) => {
      if (amount === null) return;
      const price = toNumber(amount);
      levels.push({ id: `${order.id}-${part}`, kind: order.side, price, title: `${name} ${part}` });
    };
    add("limit", order.price);
    add("trigger", order.trigger_price);
    const prices = [
      order.price !== null && `limit ${formatPrice(order.price)}`,
      order.trigger_price !== null && `trigger ${formatPrice(order.trigger_price)}`,
    ].filter(Boolean);
    notes.push(`${name} waits, ${prices.join(", ") || "at market"}`);
  }
  return { trades, levels, notes };
}

/**
 * The bar an order belongs to. An order placed while the market was shut goes to the next bar, when
 * it could first trade. Null when that bar is not on the chart.
 */
export function barForTrade(
  placedAt: string,
  bars: readonly Bar[],
  timeframe: Timeframe,
): number | null {
  const ms = Date.parse(placedAt);
  const first = bars[0];
  if (!first || Number.isNaN(ms)) return null;
  const time = barTimeAt(ms, first.time, timeframe);
  if (time < first.time) return null;
  return bars.find((bar) => bar.time >= time)?.time ?? null;
}

/**
 * The bar a fill belongs to. On intraday bars it is the last one that had begun, in the same session:
 * a fill at the close is not in any later bar.
 */
function barForFill(filledAt: string, bars: readonly Bar[], timeframe: Timeframe): number | null {
  if (!isIntraday(timeframe)) return barForTrade(filledAt, bars, timeframe);
  const ms = Date.parse(filledAt);
  const bar = bars.findLast(({ time }) => time * 1000 <= ms);
  return bar && istDay(bar.time * 1000) === istDay(ms) ? bar.time : null;
}

/**
 * One marker per bar, side and label, oldest first, as the chart library needs them.
 * shortcut: an order that fills in parts over several sessions is marked in the last one, show each
 * fill when the backend lists them.
 */
export function tradeMarkers(
  trades: readonly Trade[],
  bars: readonly Bar[],
  timeframe: Timeframe,
): TradeMarker[] {
  const totals = new Map<string, TradeMarker & { quantity: number }>();
  for (const { side, quantity, placedAt, filledAt, label } of trades) {
    const time =
      filledAt === null
        ? barForTrade(placedAt, bars, timeframe)
        : barForFill(filledAt, bars, timeframe);
    if (time === null) continue;
    const text = label ?? (side === "BUY" ? "B" : "S");
    const key = `${time}-${side}-${text}`;
    const total = totals.get(key) ?? { time, side, text, quantity: 0 };
    total.quantity += quantity;
    totals.set(key, total);
  }
  return [...totals.values()]
    .sort((a, b) => a.time - b.time)
    .map(({ time, side, text, quantity }) => ({
      time,
      side,
      text: `${text} ${formatQuantity(quantity)}`,
    }));
}
