import { useCallback, useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { usePlaceOrder } from "@/api/queries";
import type { OrderTicket, OrderView } from "@/api/types";

import type { OrderFields } from "./draft";

export type Outcome =
  | { kind: "answered"; order: OrderView }
  /** `placed` is unknown when no clear answer came back, for example on a lost connection. */
  | { kind: "failed"; ticket: OrderTicket; message: string; placed: "no" | "unknown" };

const sameOrder = (ticket: OrderTicket, order: OrderFields): boolean =>
  ticket.symbol === order.symbol &&
  ticket.side === order.side &&
  ticket.quantity === order.quantity &&
  ticket.order_type === order.order_type &&
  ticket.price === order.price &&
  ticket.trigger_price === order.trigger_price;

const wasRefused = (error: unknown): boolean =>
  error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 408;

/** Sends orders one at a time and makes sure that sending one again can't place it twice. */
export function usePlacement() {
  const { mutateAsync, isPending } = usePlaceOrder();
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  // A ref, because two clicks can arrive before React draws the pending state.
  const sending = useRef(false);
  const unanswered = useRef<OrderTicket | null>(null);

  /** Gives a reviewed order its id. An order that never got an answer keeps the id it had. */
  const prepare = useCallback((order: OrderFields): OrderTicket => {
    const earlier = unanswered.current;
    if (earlier && sameOrder(earlier, order)) return earlier;
    return { ...order, client_order_id: crypto.randomUUID() };
  }, []);

  /** Resolves to true when the backend answered, also when it rejected the order. */
  const send = useCallback(
    async (ticket: OrderTicket): Promise<boolean> => {
      if (sending.current) return false;
      sending.current = true;
      unanswered.current = ticket;
      setOutcome(null);
      try {
        const order = await mutateAsync(ticket);
        unanswered.current = null;
        setOutcome({ kind: "answered", order });
        return true;
      } catch (error) {
        const placed = wasRefused(error) ? "no" : "unknown";
        setOutcome({ kind: "failed", ticket, message: errorMessage(error), placed });
        return false;
      } finally {
        sending.current = false;
      }
    },
    [mutateAsync],
  );

  const clear = useCallback(() => setOutcome(null), []);

  return { prepare, send, clear, outcome, isPending };
}

export type Placement = ReturnType<typeof usePlacement>;
