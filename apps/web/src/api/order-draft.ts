import { type Decode, nullable, number, object, oneOf, isoInstant, text } from "./http/decode";
import { ORDER_TYPES, type OrderDraft } from "./types";

const instant: Decode<string> = (value, path) => {
  isoInstant(value, path);
  return text(value, path);
};

const orderDraft = object<OrderDraft>({
  id: text,
  ticket: object({
    symbol: text,
    side: oneOf(["BUY", "SELL"]),
    quantity: number,
    order_type: oneOf(ORDER_TYPES),
    price: nullable(number),
    trigger_price: nullable(number),
  }),
  estimated_value: nullable(number),
  estimated_charges: nullable(number),
  draft_hash: text,
  expires_at: instant,
});

/** Null for anything that is not a whole draft, because a person must not confirm half an order. */
export function readDraft(value: unknown): OrderDraft | null {
  try {
    return orderDraft(value, "draft");
  } catch {
    return null;
  }
}
