import { useEffect, useRef, type KeyboardEvent } from "react";

import type { AccountSnapshot, OrderTicket } from "@/api/types";
import { Button } from "@/components/ui/button";
import { CloseNote, PriceMarks } from "@/components/live-price";
import { formatInr, formatQuantity } from "@/lib/format";
import { exchangeOf, tickerOf } from "@/lib/instrument";
import { orderName, SIDE_WORD } from "@/lib/order-words";

import { ValueLines } from "./value-lines";

interface Props {
  ticket: OrderTicket;
  account: AccountSnapshot;
  isPending: boolean;
  /** Trading was stopped, or the role changed, while the order was being reviewed. */
  blocked: boolean;
  onPlace: () => void;
  onBack: () => void;
}

export function ReviewStep({ ticket, account, isPending, blocked, onPlace, onBack }: Props) {
  const place = useRef<HTMLButtonElement>(null);
  useEffect(() => place.current?.focus(), []);
  const inactive = isPending || blocked;
  const backOnEscape = (event: KeyboardEvent) => {
    if (event.key === "Escape" && !isPending) onBack();
  };

  return (
    <section aria-label="Review paper order" className="flex min-h-0 flex-1 flex-col">
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3">
        <h3 className="font-semibold">Check this order</h3>
        <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1">
          <Line name="Side" value={SIDE_WORD[ticket.side]} />
          <Line name="Symbol" value={tickerOf(ticket.symbol)} />
          <Line name="Exchange" value={exchangeOf(ticket.symbol)} />
          <Line name="Quantity" value={formatQuantity(ticket.quantity)} />
          <Line name="Type" value={ticket.order_type} />
          {ticket.trigger_price !== null && (
            <Line name="Trigger price" value={formatInr(ticket.trigger_price)} />
          )}
          {ticket.price !== null && <Line name="Limit price" value={formatInr(ticket.price)} />}
        </dl>
        <CloseNote symbol={ticket.symbol} />
        <PriceMarks symbol={ticket.symbol} />
        <div className="border-t pt-3">
          <ValueLines order={ticket} account={account} />
        </div>
      </div>
      <div className="flex gap-2 border-t p-3">
        <Button
          variant="outline"
          aria-disabled={isPending}
          onKeyDown={backOnEscape}
          onClick={() => !isPending && onBack()}
        >
          Back
        </Button>
        {/* aria-disabled keeps the focus here, so Enter can try again after a failure. */}
        <Button
          ref={place}
          className="min-w-0 flex-1 aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
          aria-disabled={inactive}
          onClick={(event) => {
            // The second click of a double click on "Review order" lands here.
            if (event.detail > 1 || inactive) return;
            onPlace();
          }}
          onKeyDown={(event) => {
            // Enter held down in a field must review the order, not also place it.
            if (event.repeat) event.preventDefault();
            else backOnEscape(event);
          }}
        >
          <span className="truncate">{isPending ? "Sending paper order" : orderName(ticket)}</span>
        </Button>
      </div>
    </section>
  );
}

function Line({ name, value }: { name: string; value: string }) {
  return (
    <>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="text-right font-medium">{value}</dd>
    </>
  );
}
