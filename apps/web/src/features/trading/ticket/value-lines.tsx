import type { AccountSnapshot } from "@/api/types";
import { MoneyPair } from "@/components/money-pair";
import { formatMoney } from "@/lib/format";
import { currencyOf } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
import { rateOf, usePurse } from "@/lib/purse";
import { cn } from "@/lib/utils";
import { selectLast, useQuoteValue } from "@/live/hooks";

import type { OrderFields } from "./draft";
import { referencePrice } from "./order-rules";
import { useHeldCash } from "./use-held-cash";

/** Follows the live price on its own, so a tick never re-renders the fields being typed in. */
export function ValueLines({
  order,
  account,
  brief = false,
}: {
  order: OrderFields;
  account: AccountSnapshot;
  /** Without the line about charges, for the review, which says it itself. */
  brief?: boolean;
}) {
  const last = useQuoteValue(order.symbol, selectLast);
  const price = referencePrice(order, last);
  const value = price !== null && order.quantity > 0 ? price * order.quantity : null;
  const currency = currencyOf(order.symbol);
  const purse = usePurse(account, currency);
  const held = useHeldCash(purse);
  const free = Math.max(0, toNumber(purse.cash) - held);
  const after = value === null ? null : free + (order.side === "BUY" ? -value : value);

  return (
    <div className="flex flex-col gap-0.5">
      <dl className="grid grid-cols-[1fr_auto] items-baseline gap-x-3 gap-y-1 text-xs tabular-nums">
        <dt className="text-muted-foreground">
          {order.order_type === "MARKET" ? "Order value, about" : "Order value"}
        </dt>
        <dd className="text-right text-base font-semibold">
          <MoneyPair value={value} currency={currency} rate={rateOf(account, currency)} />
        </dd>
        <dt className="text-muted-foreground">Free cash after</dt>
        <dd className={cn("text-right", after !== null && after < 0 && "text-destructive")}>
          {formatMoney(after, currency)}
        </dd>
      </dl>
      {!(brief && held === 0) && (
        <p className="text-2xs text-muted-foreground">
          {!brief && "Charges are added when the order fills. "}
          {held > 0 && `${formatMoney(held, currency)} is held for waiting orders.`}
        </p>
      )}
    </div>
  );
}
