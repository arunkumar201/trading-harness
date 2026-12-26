import { useCallback, useSyncExternalStore } from "react";

import { useRisk } from "@/api/queries";
import type { AccountSnapshot, OrderTicket } from "@/api/types";
import { formatInr } from "@/lib/format";
import { currencyOf, labelOf } from "@/lib/instrument";
import { rupeesFor } from "@/lib/purse";
import { cn } from "@/lib/utils";
import { selectLast, useFeed, useQuoteValue } from "@/live/hooks";

import { limitEffects } from "./limit-effects";
import { referencePrice } from "./order-rules";

/** The limits before and after this order. Only the review shows it, just before the last press. */
export function LimitLines({ order, account }: { order: OrderTicket; account: AccountSnapshot }) {
  const { quotes } = useFeed();
  const { data: risk } = useRisk();
  const last = useQuoteValue(order.symbol, selectLast);
  const { positions } = account;
  const subscribe = useCallback(
    (listener: () => void) => {
      const stops = positions.map(({ symbol }) => quotes.subscribe(symbol, listener));
      return () => stops.forEach((stop) => stop());
    },
    [quotes, positions],
  );
  const priceOf = (symbol: string) => selectLast(quotes.get(symbol));
  // Drawn again when a held stock moves, because equity is a part of these figures.
  useSyncExternalStore(subscribe, () =>
    positions.map(({ symbol }) => priceOf(symbol) ?? "").join(),
  );

  const price = referencePrice(order, last);
  if (price === null) {
    return (
      <p className="text-xs text-muted-foreground">
        There is no price yet, so what this order does to the limits can&apos;t be shown.
      </p>
    );
  }
  const noRate = rupeesFor(account, currencyOf(order.symbol)) === null;
  const effects = limitEffects(order, account, risk, price, priceOf);
  const loss = risk?.limits.find(({ name }) => name === "max_daily_loss");
  return (
    <div className="flex flex-col gap-1">
      {effects.some(({ over }) => over) && (
        <p role="alert" className="text-xs font-medium text-destructive">
          This order goes over a limit, so expect it to be refused.
        </p>
      )}
      <table className="w-full text-xs [&_td]:pl-2 [&_td]:text-right [&_th]:font-normal">
        <caption className="pb-0.5 text-left font-medium">Effect on the limits</caption>
        <thead className="text-muted-foreground">
          <tr>
            <th scope="col" className="text-left">
              Limit
            </th>
            <th scope="col" className="pl-2 text-right">
              Now
            </th>
            <th scope="col" className="pl-2 text-right">
              After
            </th>
            <th scope="col" className="pl-2 text-right">
              Most
            </th>
          </tr>
        </thead>
        <tbody>
          {effects.map(({ name, before, after, limit, over }) => (
            <tr key={name}>
              <th scope="row" className="text-left text-muted-foreground">
                {name}
              </th>
              {before !== null && <td>{before}</td>}
              <td
                colSpan={before === null ? 2 : 1}
                className={cn("font-medium", over && "text-destructive")}
              >
                {after}
                {over && " Over"}
              </td>
              <td className="text-muted-foreground">{limit}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {noRate && (
        <p className="text-xs text-muted-foreground">
          The limits on money are in rupees, and there is no exchange rate yet to work them out
          with.
        </p>
      )}
      {loss?.used && (
        <p className="text-xs text-muted-foreground">
          Loss this session: {formatInr(loss.used)} of {formatInr(loss.limit)}.
        </p>
      )}
      {risk?.exceptions.includes(order.symbol) && (
        <p className="text-xs">
          {labelOf(order.symbol)} has rules of its own, which can be tighter.
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        An estimate, before charges. Every limit is checked again when the order is placed.
      </p>
    </div>
  );
}
