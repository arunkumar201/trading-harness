import type { OrderView } from "@/api/types";

/**
 * The orders of the account and of the pages of the history as one list, newest first. The account's
 * copy of an order counts, because it is read again every few seconds.
 */
export function allOrders(
  live: readonly OrderView[],
  pages: readonly { orders: readonly OrderView[] }[] = [],
): OrderView[] {
  const known = new Set(live.map(({ id }) => id));
  const older = pages.flatMap(({ orders }) => orders).filter(({ id }) => !known.has(id));
  if (!older.length) return [...live];
  // An order can be on two pages when a new one pushed it down between the two reads.
  const byId = new Map([...live, ...older].map((order) => [order.id, order]));
  return [...byId.values()].toSorted((a, b) => Date.parse(b.placed_at) - Date.parse(a.placed_at));
}
