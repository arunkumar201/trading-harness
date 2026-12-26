import { memo, type ReactNode } from "react";

import type { AccountSnapshot, Money, Position } from "@/api/types";
import { useDisplay } from "@/lib/display";
import {
  formatInr,
  formatInrWhole,
  formatPercent,
  formatPrice,
  formatSignedInr,
  toneClass,
} from "@/lib/format";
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
  return <>{formatPrice(toRupees(useLast(position)))}</>;
}

export function ValueCell({ position }: { position: Position }) {
  return <>{formatPrice(toRupees(useLast(position) * position.quantity))}</>;
}

export function PnlCell({ position }: { position: Position }) {
  const cost = costOf(position);
  return <Pnl amount={useLast(position) * position.quantity - cost} cost={cost} />;
}

/** Kept apart from the rows: this one follows every symbol held. */
export function TotalsBar({ account }: { account: AccountSnapshot }) {
  const { positions } = account;
  const value = useLiveHoldings(positions);
  const cost = positions.reduce((sum, item) => sum + costOf(item), 0);
  const equity = toPaise(account.cash) + value;
  return (
    <dl className="flex shrink-0 flex-wrap items-baseline gap-x-5 gap-y-0.5 border-t px-2.5 py-1.5">
      <Total name="Value" title={formatInr(toRupees(value))}>
        {formatInrWhole(toRupees(value))}
      </Total>
      <Total name="Unrealised P&L" title="Before charges">
        <Change paise={value - cost} base={cost} />
      </Total>
      <Booked realised={account.realised_pnl} charges={account.charges_paid} />
      <Total name="Exposure" title="The shares held, as a part of equity">
        {formatPercent(percentOf(value, equity), { signed: false })}
      </Total>
    </dl>
  );
}

/** These change with a fill and not with a price. */
const Booked = memo(function Booked({ realised, charges }: { realised: Money; charges: Money }) {
  useDisplay(); // drawn again when the person chooses another zone or number style
  return (
    <>
      <Total name="Realised P&L" title="On shares that were sold, before charges">
        <span className={toneClass(toPaise(realised))}>{formatSignedInr(realised)}</span>
      </Total>
      <Total name="Charges paid">{formatInr(charges)}</Total>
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

/** Both in paise. */
function Pnl({ amount, cost }: { amount: number; cost: number }) {
  return (
    <span
      className={cn(
        toneClass(amount),
        "inline-flex flex-col items-end whitespace-nowrap @lg:flex-row @lg:gap-1.5",
      )}
    >
      <span>{formatSignedInr(toRupees(amount))}</span>
      <span>{formatPercent(percentOf(amount, cost))}</span>
    </span>
  );
}
