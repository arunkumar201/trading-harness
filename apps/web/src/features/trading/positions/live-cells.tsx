import { memo, type ReactNode } from "react";

import type { AccountSnapshot, Money, Position } from "@/api/types";
import { MoneyPair } from "@/components/money-pair";
import { useDisplay } from "@/lib/display";
import { currencyName, formatMoney, formatPercent, formatPriceIn, toneClass } from "@/lib/format";
import { rateOf, rupeesFor, usePurse } from "@/lib/purse";
import { cn } from "@/lib/utils";
import { selectLast, useQuoteValue } from "@/live/hooks";

import { Change } from "../account/figures";
import { percentOf, toPaise, toRupees } from "../account/paise";
import { costOf, useLiveHoldings } from "../account/use-live-holdings";

/** The live price in paise, or the account's own last price until the first tick. */
function useLast({ symbol, last_price }: Position): number {
  return toPaise(useQuoteValue(symbol, selectLast) ?? last_price);
}

export function LastCell({ position }: { position: Position }) {
  return <>{formatPriceIn(position.currency, toRupees(useLast(position)))}</>;
}

export function ValueCell({ position }: { position: Position }) {
  return <>{formatPriceIn(position.currency, toRupees(useLast(position) * position.quantity))}</>;
}

export function PnlCell({ position }: { position: Position }) {
  const cost = costOf(position);
  return (
    <Pnl
      amount={useLast(position) * position.quantity - cost}
      cost={cost}
      currency={position.currency}
    />
  );
}

/** Kept apart from the rows: this one follows every symbol held. One line for each currency. */
export function TotalsBar({ account }: { account: AccountSnapshot }) {
  if (!account.total) return <Totals account={account} currency="INR" />;
  return account.balances.map(({ currency }) => (
    <Totals key={currency} account={account} currency={currency} />
  ));
}

function Totals({ account, currency }: { account: AccountSnapshot; currency: string }) {
  const { total } = account;
  const { positions, cash, realised_pnl, charges_paid } = usePurse(account, currency);
  const value = useLiveHoldings(positions);
  const cost = positions.reduce((sum, item) => sum + costOf(item), 0);
  const share = total
    ? percentOf(value * (rupeesFor(account, currency) ?? Number.NaN), toPaise(total.equity))
    : percentOf(value, toPaise(cash) + value);
  return (
    <dl className="flex shrink-0 flex-wrap items-baseline gap-x-5 gap-y-0.5 border-t px-2.5 py-1.5">
      {total && <Total name="In">{currencyName(currency)}</Total>}
      <Total name="Value" title={formatMoney(toRupees(value), currency)}>
        <MoneyPair
          value={toRupees(value)}
          currency={currency}
          rate={rateOf(account, currency)}
          whole
        />
      </Total>
      <Total name="Unrealised P&L" title="Before charges">
        <Change paise={value - cost} base={cost} currency={currency} />
      </Total>
      <Booked realised={realised_pnl} charges={charges_paid} currency={currency} />
      <Total name="Exposure" title="The shares held, as a part of equity">
        {formatPercent(share, { signed: false })}
      </Total>
    </dl>
  );
}

/** These change with a fill and not with a price. */
const Booked = memo(function Booked({
  realised,
  charges,
  currency,
}: {
  realised: Money;
  charges: Money;
  currency: string;
}) {
  useDisplay(); // drawn again when the person chooses another zone or number style
  return (
    <>
      <Total name="Realised P&L" title="On shares that were sold, before charges">
        <span className={toneClass(toPaise(realised))}>
          {formatMoney(realised, currency, { signed: true })}
        </span>
      </Total>
      <Total name="Charges paid">{formatMoney(charges, currency)}</Total>
    </>
  );
});

function Total({ name, title, children }: { name: string; title?: string; children: ReactNode }) {
  return (
    <div className="flex gap-1.5 whitespace-nowrap" title={title}>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  );
}

/** Both in paise, or in cents. */
function Pnl({ amount, cost, currency }: { amount: number; cost: number; currency: string }) {
  return (
    <span
      className={cn(
        toneClass(amount),
        "inline-flex flex-col items-end whitespace-nowrap @lg:flex-row @lg:gap-1.5",
      )}
    >
      <span>{formatMoney(toRupees(amount), currency, { signed: true })}</span>
      <span>{formatPercent(percentOf(amount, cost))}</span>
    </span>
  );
}
