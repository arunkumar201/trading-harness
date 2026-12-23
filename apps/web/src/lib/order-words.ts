import type { OrderStatus, OrderView, Side } from "@/api/types";
import { formatInr, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";

export const SIDE_WORD: Record<Side, string> = { BUY: "Buy", SELL: "Sell" };

export const STATUS_WORD: Record<OrderStatus, string> = {
  OPEN: "Waiting",
  PARTIAL: "Part filled",
  COMPLETE: "Filled",
  CANCELLED: "Cancelled",
  REJECTED: "Rejected",
};

export const isWaiting = (status: OrderStatus): boolean =>
  status === "OPEN" || status === "PARTIAL";

/** Buy 10 RELIANCE, or Buy 10 RELIANCE BSE */
export function orderName(order: { side: Side; quantity: number; symbol: string }): string {
  return `${SIDE_WORD[order.side]} ${formatQuantity(order.quantity)} ${labelOf(order.symbol)}`;
}

export function outcomeText(order: OrderView): string {
  switch (order.status) {
    case "REJECTED":
      return order.reason ?? "The order broke a trading rule.";
    case "COMPLETE":
      return `Filled at ${formatInr(order.average_price)}. Charges ${formatInr(order.charges)}.`;
    case "PARTIAL":
      return `${formatQuantity(order.filled_quantity)} filled at ${formatInr(order.average_price)}. The rest is waiting.`;
    case "CANCELLED":
      return order.reason ?? "The order was cancelled.";
    default:
      // On the sample market it fills at once, so a waiting one is waiting for a session to end.
      if (order.order_type === "MARKET") {
        return "It fills at the next session's close or later. You can cancel it under Orders.";
      }
      return "It fills when its price comes. You can cancel it under Orders.";
  }
}
