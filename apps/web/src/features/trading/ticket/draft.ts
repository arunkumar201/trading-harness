import type { HarnessApi } from "@/api/client";
import type { FillsIn, Money, OrderTicket, OrderType, Side } from "@/api/types";
import { nearestPrice, tickSize } from "@/lib/tick";
import type { Exchange } from "@/lib/instrument";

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
  type?: OrderType;
  trigger?: number;
}

/** The order without its id. */
export type OrderFields = Omit<OrderTicket, "client_order_id">;

const LIVE_HELP: Record<OrderType, string> = {
  MARKET: "Fills now at the current market price.",
  LIMIT: "Fills only at your price or better.",
  SL: "Waits for the trigger price, then becomes a limit order.",
  "SL-M": "Waits for the trigger price, then fills at the market price.",
};

/** The backend never fills an order at the moment it is placed. This is while no trades fill one. */
const CLOSE_HELP: Record<OrderType, string> = {
  MARKET: "Waits for the next session's close, then fills there.",
  LIMIT: "Waits for the next session's close. Fills only at your price or better.",
  SL: "Waits for a close past the trigger price, then becomes a limit order.",
  "SL-M": "Waits for a close past the trigger price, then fills there.",
};

/** While sample prices come in, during the day or in a practice session. */
const SAMPLE_HELP: Record<OrderType, string> = {
  MARKET: "Fills at the next sample price, in some seconds.",
  LIMIT: "Fills at a sample price, only at your price or better.",
  SL: "Waits for a sample price past the trigger, then becomes a limit order.",
  "SL-M": "Waits for a sample price past the trigger, then fills there.",
};

export function typeHelp(
  type: OrderType,
  kind: HarnessApi["kind"],
  fillsIn: FillsIn = "CLOSE",
): string {
  if (kind !== "api") return LIVE_HELP[type];
  if (fillsIn === "CLOSE") return CLOSE_HELP[type];
  const shut = fillsIn === "PRACTICE" ? "The market is shut, so this is a practice session. " : "";
  return shut + SAMPLE_HELP[type];
}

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

/** A typed price as the API takes it: "1,500.50" is sent as "1500.5". */
function priceText(text: string): Money | null {
  const value = parsePrice(text);
  return value === null ? null : String(value);
}

/** The nearest valid price as text for a field, or nothing when no price is known yet. */
export function toTickText(
  price: number | null | undefined,
  exchange: Exchange = "NSE",
  least = 0,
): string {
  if (!price) return "";
  return nearestPrice(price, tickSize(price, exchange, least)).toFixed(2);
}

export function draftFrom(seed: TicketSeed | null, exchange: Exchange = "NSE", least = 0): Draft {
  return {
    side: seed?.side ?? "BUY",
    type: seed?.type ?? (seed?.price ? "LIMIT" : "MARKET"),
    quantity: String(seed?.quantity ?? 1),
    price: toTickText(seed?.price, exchange, least),
    trigger: toTickText(seed?.trigger, exchange, least),
  };
}

/** Fills a price only at the moment its field appears. After that it belongs to the person. */
export function withType(
  draft: Draft,
  type: OrderType,
  last: number | null,
  exchange: Exchange = "NSE",
  least = 0,
): Draft {
  const now = toTickText(last, exchange, least);
  return {
    ...draft,
    type,
    price: needsPrice(type) && !needsPrice(draft.type) ? now : draft.price,
    trigger: needsTrigger(type) && !needsTrigger(draft.type) ? now : draft.trigger,
  };
}

export function toOrder(symbol: string, draft: Draft): OrderFields {
  return {
    symbol,
    side: draft.side,
    quantity: parseQuantity(draft.quantity) ?? 0,
    order_type: draft.type,
    price: needsPrice(draft.type) ? priceText(draft.price) : null,
    trigger_price: needsTrigger(draft.type) ? priceText(draft.trigger) : null,
  };
}
