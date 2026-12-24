import {
  ORDER_TYPES,
  type OrderStatus,
  type OrderType,
  type Side,
  type TradingState,
} from "../../types";
import { isRecord } from "../storage";

/** Everything here is in whole paise and whole shares, so sums are exact. */
export interface StoredOrder {
  id: string;
  clientOrderId: string;
  symbol: string;
  side: Side;
  quantity: number;
  filled: number;
  type: OrderType;
  price: number | null;
  trigger: number | null;
  /** True once an SL order has been triggered and waits as a limit order. */
  triggered: boolean;
  status: OrderStatus;
  averagePrice: number | null;
  charges: number;
  reason: string | null;
  placedAt: string;
  /** Left out while it waits, and on orders saved before this was kept. */
  filledAt?: string;
}

export interface Holding {
  symbol: string;
  quantity: number;
  /** What the shares cost in total, before charges. */
  cost: number;
  /** The session of the latest buy, and how many shares it added. They can't be sold in it (T+1). */
  boughtSession: number;
  boughtQuantity: number;
}

export interface SessionEquity {
  session: number;
  equity: number;
}

export interface AccountState {
  seed: number;
  cash: number;
  realised: number;
  charges: number;
  holdings: Holding[];
  /** Newest first. */
  orders: StoredOrder[];
  nextOrder: number;
  kill: { engaged: boolean; reason: string | null };
  /** Set while only sells are taken, with the reason. An account saved by an older version has none. */
  onlySells?: string | null;
  /** Equity at the previous close, which the daily loss is measured from. */
  dayStart: SessionEquity;
  /** Equity at each close since the account opened. An account saved by an older version has none. */
  closes?: SessionEquity[];
}

export const STARTING_CASH = 1_000_000 * 100;

export const LIMITS = {
  max_order_value: 200_000,
  max_position_pct: 25,
  max_open_positions: 10,
  max_daily_loss: 30_000,
  /** The bands of the exchange decide. No step of theirs is smaller. */
  tick_size: 0.01,
} as const;

/** Cash plus the cost of what is held plus charges, less realised profit, is always the starting cash. */
export function isBalanced({ cash, holdings, charges, realised }: AccountState): boolean {
  const cost = holdings.reduce((sum, holding) => sum + holding.cost, 0);
  return cash + cost + charges - realised === STARTING_CASH;
}

/** What new orders the account takes now, and why not every one. */
export function tradingOf({ kill, onlySells }: AccountState): {
  trading_state: TradingState;
  trading_state_reason: string | null;
} {
  if (kill.engaged) return { trading_state: "HALTED", trading_state_reason: kill.reason };
  const reason = onlySells ?? null;
  return { trading_state: reason === null ? "ACTIVE" : "REDUCING", trading_state_reason: reason };
}

const isWhole = (value: unknown): value is number => Number.isSafeInteger(value);
const isText = (value: unknown): value is string => typeof value === "string";
const orNull = (check: (value: unknown) => boolean, value: unknown) =>
  value === null || check(value);

const isHolding = (value: unknown): boolean =>
  isRecord(value) &&
  isText(value["symbol"]) &&
  isWhole(value["quantity"]) &&
  value["quantity"] > 0 &&
  [value["cost"], value["boughtSession"], value["boughtQuantity"]].every(isWhole);

const isSessionEquity = (value: unknown): boolean =>
  isRecord(value) && isWhole(value["session"]) && isWhole(value["equity"]);

const STATUSES: unknown[] = ["OPEN", "COMPLETE", "CANCELLED", "REJECTED"];
const TYPES: readonly unknown[] = ORDER_TYPES;

const isOrder = (value: unknown): boolean =>
  isRecord(value) &&
  [value["id"], value["clientOrderId"], value["symbol"], value["placedAt"]].every(isText) &&
  (value["side"] === "BUY" || value["side"] === "SELL") &&
  STATUSES.includes(value["status"]) &&
  TYPES.includes(value["type"]) &&
  typeof value["quantity"] === "number" &&
  typeof value["triggered"] === "boolean" &&
  isWhole(value["filled"]) &&
  isWhole(value["charges"]) &&
  [value["price"], value["trigger"], value["averagePrice"]].every((v) => orNull(isWhole, v)) &&
  orNull(isText, value["reason"]) &&
  (value["filledAt"] === undefined || isText(value["filledAt"]));

/** Browser storage can be edited or half written, so a saved account is checked before it is used. */
export function isAccountState(value: unknown): value is AccountState {
  if (!isRecord(value)) return false;
  const { kill, onlySells, dayStart, closes, holdings, orders } = value;
  return (
    ["seed", "cash", "realised", "charges", "nextOrder"].every((name) => isWhole(value[name])) &&
    isRecord(kill) &&
    typeof kill["engaged"] === "boolean" &&
    orNull(isText, kill["reason"]) &&
    (onlySells === undefined || orNull(isText, onlySells)) &&
    isSessionEquity(dayStart) &&
    (closes === undefined || (Array.isArray(closes) && closes.every(isSessionEquity))) &&
    Array.isArray(holdings) &&
    holdings.every(isHolding) &&
    Array.isArray(orders) &&
    orders.every(isOrder) &&
    isBalanced(value as unknown as AccountState)
  );
}
