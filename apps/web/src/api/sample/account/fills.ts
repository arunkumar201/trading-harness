import { withSlippage } from "../money";
import type { StoredOrder } from "./state";

/**
 * The price an order fills at when the market trades at `last`, or null while it has to wait. Marks
 * an SL order as triggered on the way.
 */
export function fillPrice(order: StoredOrder, last: number): number | null {
  const buy = order.side === "BUY";
  if (order.trigger !== null && !order.triggered) {
    if (buy ? last < order.trigger : last > order.trigger) return null;
    order.triggered = true;
  }
  const market = withSlippage(last, order.side);
  if (order.price === null) return market;
  if (buy ? last > order.price : last < order.price) return null;
  return buy ? Math.min(order.price, market) : Math.max(order.price, market);
}
