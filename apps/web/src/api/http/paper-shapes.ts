import { type AccountSnapshot, ORDER_TYPES, type OrderView } from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";
import { stockKey } from "./market-shapes";

export const orderView = object<OrderView>({
  id: text,
  symbol: stockKey,
  side: oneOf(["BUY", "SELL"]),
  quantity: number,
  filled_quantity: number,
  order_type: oneOf(ORDER_TYPES),
  // Older answers leave these two out.
  price: nullable(number),
  trigger_price: nullable(number),
  status: oneOf(["OPEN", "PARTIAL", "COMPLETE", "CANCELLED", "REJECTED"]),
  average_price: nullable(number),
  charges: number,
  reason: nullable(text),
  placed_at: text,
});

export const accountSnapshot = object<AccountSnapshot>({
  cash: number,
  equity: number,
  starting_cash: number,
  realised_pnl: number,
  unrealised_pnl: number,
  charges_paid: number,
  positions: list(
    object({
      symbol: stockKey,
      quantity: number,
      average_price: number,
      last_price: number,
      market_value: number,
      unrealised_pnl: number,
      sellable_quantity: number,
    }),
  ),
  orders: list(orderView),
  limits: object({
    max_order_value: number,
    max_position_pct: number,
    max_open_positions: number,
    max_daily_loss: number,
  }),
  kill_switch: object({ engaged: flag, reason: nullable(text) }),
  synthetic: flag,
  as_of: nullable(text),
});
