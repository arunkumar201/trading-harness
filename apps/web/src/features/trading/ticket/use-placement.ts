import { useCallback, useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { usePlaceOrder } from "@/api/queries";
import type { Money, OrderTicket, OrderView } from "@/api/types";
import { toNumber } from "@/lib/money";
import { newUuid } from "@/lib/uuid";
import { personalKey } from "@/lib/belongings";

import type { OrderFields } from "./draft";

export type Outcome =
  | { kind: "answered"; order: OrderView }
  /** `placed` is unknown when no clear answer came back, for example on a lost connection. */
  | { kind: "failed"; ticket: OrderTicket; message: string; placed: "no" | "unknown" };

/** By value: a page from before prices were text may have left a number in this tab's storage. */
const samePrice = (a: Money | null, b: Money | null): boolean => toNumber(a) === toNumber(b);

const sameOrder = (ticket: OrderTicket, order: OrderFields): boolean =>
  ticket.symbol === order.symbol &&
  ticket.side === order.side &&
  ticket.quantity === order.quantity &&
  ticket.order_type === order.order_type &&
  samePrice(ticket.price, order.price) &&
  samePrice(ticket.trigger_price, order.trigger_price);

/** Codes of a 503 that say nothing was changed. `outcome_unknown` is not one of them. */
const NOTHING_CHANGED = ["unavailable", "core_unavailable", "not_writer"];

const wasRefused = (error: unknown): boolean =>
  error instanceof ApiError &&
  ((error.status >= 400 && error.status < 500 && error.status !== 408) ||
    NOTHING_CHANGED.includes(error.code));

/**
 * Orders that never got an answer. Kept for this tab outside the panel, which goes away when another
 * tab opens or the page reloads: sending the same order again must not place it twice.
 */
const KEY = "harness.unanswered-orders";

function unanswered(): OrderTicket[] {
  try {
    const saved: unknown = JSON.parse(sessionStorage.getItem(personalKey(KEY)) ?? "[]");
    return Array.isArray(saved) ? (saved as OrderTicket[]) : [];
  } catch {
    return [];
  }
}

/** Keeps `ticket` while its answer is awaited, and forgets it once one has come. */
function remember(ticket: OrderTicket, waiting: boolean): void {
  const others = unanswered().filter((item) => item.client_order_id !== ticket.client_order_id);
  try {
    sessionStorage.setItem(
      personalKey(KEY),
      JSON.stringify(waiting ? [...others, ticket] : others),
    );
  } catch {
    // Storage is full or blocked. The order still goes, without this protection across a reload.
  }
}

/** Sends orders one at a time and makes sure that sending one again can't place it twice. */
export function usePlacement() {
  const { mutateAsync, isPending } = usePlaceOrder();
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  // A ref, because two clicks can arrive before React draws the pending state.
  const sending = useRef(false);

  /** Gives a reviewed order its id. An order that never got an answer keeps the id it had. */
  const prepare = useCallback((order: OrderFields): OrderTicket => {
    const earlier = unanswered().find((ticket) => sameOrder(ticket, order));
    return earlier ?? { ...order, client_order_id: newUuid() };
  }, []);

  /** Resolves to true when the backend answered, also when it rejected the order. */
  const send = useCallback(
    async (ticket: OrderTicket): Promise<boolean> => {
      if (sending.current) return false;
      sending.current = true;
      const triedBefore = unanswered().some(
        (item) => item.client_order_id === ticket.client_order_id,
      );
      remember(ticket, true);
      setOutcome(null);
      try {
        const order = await mutateAsync(ticket);
        remember(ticket, false);
        setOutcome({ kind: "answered", order });
        return true;
      } catch (error) {
        // A refusal says nothing about an earlier try that got no answer: the login may have run out.
        const placed = !triedBefore && wasRefused(error) ? "no" : "unknown";
        if (placed === "no") remember(ticket, false);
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
