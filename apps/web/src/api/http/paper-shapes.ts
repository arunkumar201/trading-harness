import {
  type AccountSnapshot,
  type AuditPage,
  ORDER_TYPES,
  type OrderView,
  type RiskData,
} from "../types";
import { flag, list, money, nullable, number, object, oneOf, text, withDefault } from "./decode";
import { stockKey } from "./market-shapes";

export const orderView = object<OrderView>({
  id: text,
  symbol: stockKey,
  side: oneOf(["BUY", "SELL"]),
  quantity: number,
  filled_quantity: number,
  order_type: oneOf(ORDER_TYPES),
  price: nullable(money),
  trigger_price: nullable(money),
  status: oneOf(["OPEN", "PARTIAL", "COMPLETE", "CANCELLED", "REJECTED"]),
  average_price: nullable(money),
  charges: money,
  reason: nullable(text),
  placed_at: text,
  state: nullable(
    oneOf([
      "INITIALIZED",
      "DENIED",
      "SUBMITTED",
      "ACCEPTED",
      "PARTIALLY_FILLED",
      "FILLED",
      "CANCEL_PENDING",
      "CANCELED",
      "REJECTED",
      "EXPIRED",
      "UNKNOWN",
    ]),
  ),
});

export const accountSnapshot = object<AccountSnapshot>({
  cash: money,
  equity: money,
  starting_cash: money,
  realised_pnl: money,
  unrealised_pnl: money,
  charges_paid: money,
  positions: list(
    object({
      symbol: stockKey,
      quantity: number,
      average_price: money,
      last_price: money,
      market_value: money,
      unrealised_pnl: money,
      sellable_quantity: number,
    }),
  ),
  orders: list(orderView),
  limits: object({
    max_order_value: money,
    max_position_pct: number,
    max_open_positions: number,
    max_daily_loss: money,
    tick_size: withDefault(money, "0.01"),
  }),
  kill_switch: object({ engaged: flag, reason: nullable(text) }),
  synthetic: flag,
  as_of: text,
});

export const riskData = object<RiskData>({
  limits_version: number,
  limits: list(
    object({
      name: text,
      unit: oneOf(["inr", "percent", "count"]),
      limit: money,
      used: nullable(money),
      used_pct: nullable(number),
      subject: nullable(text),
    }),
  ),
  exceptions: list(stockKey),
  trading_state: oneOf(["ACTIVE", "REDUCING", "HALTED"]),
  trading_state_reason: nullable(text),
  synthetic: flag,
  as_of: text,
});

export const auditPage = object<AuditPage>({
  entries: list(
    object({
      seq: number,
      at: text,
      actor: text,
      action: text,
      reason: nullable(text),
      limits_version: nullable(number),
      trace_id: nullable(text),
    }),
  ),
  next: nullable(number),
});
