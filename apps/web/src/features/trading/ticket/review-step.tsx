import { LoaderCircleIcon } from "lucide-react";
import { useEffect, useId, useRef, type KeyboardEvent } from "react";

import type { AccountSnapshot, OrderTicket } from "@/api/types";
import { Button } from "@/components/ui/button";
import { currencyName, formatMoney, formatQuantity } from "@/lib/format";
import { currencyOf, exchangeOf, tickerOf } from "@/lib/instrument";
import { orderName, SIDE_WORD } from "@/lib/order-words";
import { cn } from "@/lib/utils";

import { LimitLines } from "./limit-lines";
import { ValueLines } from "./value-lines";

interface Props {
  ticket: OrderTicket;
  account: AccountSnapshot;
  isPending: boolean;
  /** Trading was stopped or limited, or the role changed, while the order was being reviewed. */
  blocked: boolean;
  onPlace: () => void;
  onBack: () => void;
}

export function ReviewStep({ ticket, account, isPending, blocked, onPlace, onBack }: Props) {
  const paperId = useId();
  const place = useRef<HTMLButtonElement>(null);
  useEffect(() => place.current?.focus(), []);
  const currency = currencyOf(ticket.symbol);
  const inactive = isPending || blocked;
  const backOnEscape = (event: KeyboardEvent) => {
    if (event.key === "Escape" && !isPending) onBack();
  };

  return (
    <section aria-label="Review paper order" className="flex min-h-0 flex-1 flex-col">
      <div
        role="region"
        aria-label="Order details"
        // Nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        className="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto px-3 py-2 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        <h3 className="font-semibold">Check this order</h3>
        <dl className="grid grid-cols-2 gap-x-5 text-xs">
          <Line name="Side" value={SIDE_WORD[ticket.side]} />
          <Line name="Quantity" value={formatQuantity(ticket.quantity)} />
          <Line name="Symbol" value={tickerOf(ticket.symbol)} />
          <Line name="Exchange" value={exchangeOf(ticket.symbol)} />
          <Line name="Type" value={ticket.order_type} />
          {(account.total || currency !== "INR") && (
            <Line name="Paid in" value={currencyName(currency)} />
          )}
          {ticket.price !== null && (
            <Line name="Limit price" value={formatMoney(ticket.price, currency)} />
          )}
          {ticket.trigger_price !== null && (
            <Line name="Trigger price" value={formatMoney(ticket.trigger_price, currency)} />
          )}
        </dl>
        <div className="border-t pt-2">
          <ValueLines order={ticket} account={account} brief />
        </div>
        <div className="border-t pt-2">
          <LimitLines order={ticket} account={account} />
        </div>
      </div>
      <div className="flex gap-2 border-t px-3 py-2">
        <Button
          size="sm"
          variant="outline"
          className="max-lg:h-10"
          aria-disabled={isPending}
          onKeyDown={backOnEscape}
          onClick={() => !isPending && onBack()}
        >
          Back
        </Button>
        {/* aria-disabled keeps the focus here, so Enter can try again after a failure. */}
        <Button
          ref={place}
          size="sm"
          className={cn(
            "min-w-0 flex-1 font-medium text-white aria-disabled:cursor-not-allowed aria-disabled:opacity-50 max-lg:h-10 dark:text-neutral-950",
            ticket.side === "BUY" ? "bg-up hover:bg-up/90" : "bg-down hover:bg-down/90",
          )}
          aria-disabled={inactive}
          aria-describedby={paperId}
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
          {isPending && <LoaderCircleIcon aria-hidden className="animate-spin" />}
          <span className="truncate">
            {isPending ? "Sending paper order" : orderName(ticket)}
            {/* The description below says it to a screen reader. */}
            {!isPending && <span aria-hidden>, paper</span>}
          </span>
        </Button>
        <span id={paperId} hidden>
          A paper order. No real money is used.
        </span>
      </div>
    </section>
  );
}

function Line({ name, value }: { name: string; value: string }) {
  return (
    <div className="flex justify-between gap-2">
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="text-right font-medium">{value}</dd>
    </div>
  );
}
