import { type AccountSnapshot, ORDER_TYPES, type OrderView } from "../types";
import { flag, list, money, nullable, number, object, oneOf, text } from "./decode";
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
  }),
  kill_switch: object({ engaged: flag, reason: nullable(text) }),
  synthetic: flag,
  as_of: text,
});
