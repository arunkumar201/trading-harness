import type { OrderTicket, OrderView, Position } from "@/api/types";

export function makePosition(extra: Partial<Position> = {}): Position {
  const position = {
    symbol: "RELIANCE",
    currency: "INR",
    quantity: 10,
    average_price: "100",
    last_price: "100",
    sellable_quantity: 10,
    ...extra,
  };
  const value = position.quantity * Number(position.last_price);
  const cost = position.quantity * Number(position.average_price);
  return {
    ...position,
    market_value: value.toFixed(2),
    unrealised_pnl: (value - cost).toFixed(2),
  };
}

export function makeOrder(extra: Partial<OrderView> = {}): OrderView {
  return {
    id: "order-1",
    symbol: "RELIANCE",
    currency: "INR",
    side: "BUY",
    quantity: 10,
    filled_quantity: 0,
    order_type: "LIMIT",
    price: "95",
    trigger_price: null,
    status: "OPEN",
    average_price: null,
    charges: "0",
    reason: null,
    placed_at: "2026-12-22T05:00:00Z",
    filled_at: null,
    ...extra,
  };
}

/** The answer of a backend that fills the order at once. */
export function filled(ticket: OrderTicket, price = "100"): OrderView {
  return makeOrder({
    symbol: ticket.symbol,
    side: ticket.side,
    quantity: ticket.quantity,
    filled_quantity: ticket.quantity,
    order_type: ticket.order_type,
    price: ticket.price,
    trigger_price: ticket.trigger_price,
    status: "COMPLETE",
    average_price: price,
    charges: "12.50",
    filled_at: "2026-12-22T10:00:00Z",
  });
}
