import type { OrderTicket, OrderType, Side } from "@/api/types";

/** What is typed in the ticket. Text, so a half-typed "12." is not lost. */
export interface Draft {
  side: Side;
  type: OrderType;
  quantity: string;
  price: string;
  trigger: string;
}

export interface TicketSeed {
  side: Side;
  quantity?: number;
  price?: number;
}

/** The order without its id. */
export type OrderFields = Omit<OrderTicket, "client_order_id">;

const TICKS_PER_RUPEE = 20;

export const TYPE_HELP: Record<OrderType, string> = {
  MARKET: "Fills now at the current market price.",
  LIMIT: "Fills only at your price or better.",
  SL: "Waits for the trigger price, then becomes a limit order.",
  "SL-M": "Waits for the trigger price, then fills at the market price.",
};

export const needsPrice = (type: OrderType): boolean => type === "LIMIT" || type === "SL";
export const needsTrigger = (type: OrderType): boolean => type === "SL" || type === "SL-M";

export function parseQuantity(text: string): number | null {
  const plain = text.trim().replaceAll(",", "");
  if (!/^\d{1,9}$/.test(plain)) return null;
  const value = Number(plain);
  return value > 0 ? value : null;
}

export function parsePrice(text: string): number | null {
  const plain = text.trim().replaceAll(",", "");
  if (!/^(\d{1,9}(\.\d*)?|\.\d+)$/.test(plain)) return null;
  const value = Number(plain);
  return value > 0 ? value : null;
}

/** NSE prices move in steps of 5 paise. */
export function isOnTick(price: number): boolean {
  const ticks = price * TICKS_PER_RUPEE;
  return Math.abs(ticks - Math.round(ticks)) < 1e-6;
}

/** The nearest valid price as text for a field, or nothing when no price is known yet. */
export function toTickText(price: number | null | undefined): string {
  if (!price) return "";
  return (Math.max(1, Math.round(price * TICKS_PER_RUPEE)) / TICKS_PER_RUPEE).toFixed(2);
}

export function draftFrom(seed: TicketSeed | null): Draft {
  return {
    side: seed?.side ?? "BUY",
    type: seed?.price ? "LIMIT" : "MARKET",
    quantity: String(seed?.quantity ?? 1),
    price: toTickText(seed?.price),
    trigger: "",
  };
}

/** Fills a price only at the moment its field appears. After that it belongs to the person. */
export function withType(draft: Draft, type: OrderType, last: number | null): Draft {
  return {
    ...draft,
    type,
    price: needsPrice(type) && !needsPrice(draft.type) ? toTickText(last) : draft.price,
    trigger: needsTrigger(type) && !needsTrigger(draft.type) ? toTickText(last) : draft.trigger,
  };
}

export function toOrder(symbol: string, draft: Draft): OrderFields {
  return {
    symbol,
    side: draft.side,
    quantity: parseQuantity(draft.quantity) ?? 0,
    order_type: draft.type,
    price: needsPrice(draft.type) ? parsePrice(draft.price) : null,
    trigger_price: needsTrigger(draft.type) ? parsePrice(draft.trigger) : null,
  };
}
