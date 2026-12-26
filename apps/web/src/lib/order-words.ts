import type { OrderStatus, OrderView, Side, TradingState } from "@/api/types";
import { formatDate, formatMoney, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";

export const SIDE_WORD: Record<Side, string> = { BUY: "Buy", SELL: "Sell" };

const STATUS_WORD: Record<OrderStatus, string> = {
  OPEN: "Waiting",
  PARTIAL: "Part filled",
  COMPLETE: "Filled",
  CANCELLED: "Cancelled",
  REJECTED: "Rejected",
};

/** States that `status` alone would describe wrongly. */
const ORDER_STATE_WORD: Partial<Record<NonNullable<OrderView["state"]>, string>> = {
  UNKNOWN: "Not confirmed",
  CANCEL_PENDING: "Cancelling",
  EXPIRED: "Expired",
};

type Progress = Pick<OrderView, "status" | "state">;

export const statusWord = ({ status, state }: Progress): string =>
  (state && ORDER_STATE_WORD[state]) ?? STATUS_WORD[status];

/** Not yet with the venue, or not proven to be: the backend refuses to cancel these. */
const NOT_CANCELLABLE: Progress["state"][] = ["INITIALIZED", "SUBMITTED", "UNKNOWN"];

export const canCancel = ({ status, state }: Progress): boolean =>
  isWaiting(status) && state !== "CANCEL_PENDING" && !NOT_CANCELLABLE.includes(state);

export const STATE_WORD: Record<TradingState, string> = {
  ACTIVE: "Active",
  REDUCING: "Reducing only",
  HALTED: "Halted",
};

export const isWaiting = (status: OrderStatus): boolean =>
  status === "OPEN" || status === "PARTIAL";

/** Buy 10 RELIANCE, or Buy 10 RELIANCE BSE */
export function orderName(order: { side: Side; quantity: number; symbol: string }): string {
  return `${SIDE_WORD[order.side]} ${formatQuantity(order.quantity)} ${labelOf(order.symbol)}`;
}

type Tried = Pick<OrderView, "fills_in" | "fills_on" | "synthetic">;

/** The session an order is tried in next, or filled in. Null when the backend didn't say. */
export function sessionText({ fills_in, fills_on, synthetic }: Tried): string | null {
  if (!fills_in || !fills_on) return null;
  const day = formatDate(fills_on);
  if (fills_in === "PRACTICE") return `Sample practice session of ${day}`;
  const sample = synthetic ? ", sample prices" : "";
  return fills_in === "DAY" ? `During the day, ${day}${sample}` : `Close of ${day}${sample}`;
}

export function outcomeText(order: OrderView): string {
  if (order.state === "UNKNOWN") {
    return "It is not known yet whether this order went through. Do not send it again. Check Orders.";
  }
  switch (order.status) {
    case "REJECTED":
      return order.reason ?? "The order broke a trading rule.";
    case "COMPLETE":
      return `Filled at ${formatMoney(order.average_price, order.currency)}. Charges ${formatMoney(order.charges, order.currency)}.`;
    case "PARTIAL":
      return `${formatQuantity(order.filled_quantity)} filled at ${formatMoney(order.average_price, order.currency)}. The rest is waiting.`;
    case "CANCELLED":
      return order.reason ?? "The order was cancelled.";
    default:
      // On the sample market it fills at once, so a waiting one is waiting for a price.
      if (order.order_type === "MARKET") {
        if (order.fills_in === "PRACTICE" || order.fills_in === "DAY") {
          return "It fills at the next sample price, in some seconds. You can cancel it under Orders.";
        }
        return "It fills at the next session's close or later. You can cancel it under Orders.";
      }
      return "It fills when its price comes. You can cancel it under Orders.";
  }
}
