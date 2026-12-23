import type { Position } from "@/api/types";
import {
  formatInr,
  formatInrWhole,
  formatPercent,
  formatPrice,
  formatSignedInr,
  toneClass,
} from "@/lib/format";
import { toNumber } from "@/lib/money";
import { cn } from "@/lib/utils";
import { selectLast, useQuoteValue } from "@/live/hooks";

import { useLiveHoldings } from "../account/use-live-holdings";

/** The live price, or the account's own last price until the first tick. */
function useLast({ symbol, last_price }: Position): number {
  return useQuoteValue(symbol, selectLast) ?? toNumber(last_price);
}

export function LastCell({ position }: { position: Position }) {
  return <>{formatPrice(useLast(position))}</>;
}

export function ValueCell({ position }: { position: Position }) {
  return <>{formatPrice(useLast(position) * position.quantity)}</>;
}

/** What was paid, from the account's own figures. `average_price` is rounded and would drift. */
const costOf = ({ market_value, unrealised_pnl }: Position): number =>
  toNumber(market_value) - toNumber(unrealised_pnl);

export function PnlCell({ position }: { position: Position }) {
  const cost = costOf(position);
  return <Pnl amount={useLast(position) * position.quantity - cost} cost={cost} />;
}

/** Kept apart from the rows: this one follows every symbol held. */
export function TotalsBar({ positions }: { positions: readonly Position[] }) {
  const value = useLiveHoldings(positions);
  const cost = positions.reduce((sum, item) => sum + costOf(item), 0);
  return (
    <dl className="flex flex-wrap items-baseline gap-x-5 gap-y-0.5 px-2.5 py-1.5">
      <div className="flex gap-1.5">
        <dt className="text-muted-foreground">Value</dt>
        <dd className="font-medium" title={formatInr(value)}>
          {formatInrWhole(value)}
        </dd>
      </div>
      <div className="flex gap-1.5">
        <dt className="whitespace-nowrap text-muted-foreground">Unrealised P&L</dt>
        <dd className="flex gap-1.5 font-medium">
          <Pnl amount={value - cost} cost={cost} inline />
        </dd>
      </div>
    </dl>
  );
}

function Pnl({ amount, cost, inline }: { amount: number; cost: number; inline?: boolean }) {
  return (
    <span
      className={cn(
        toneClass(amount),
        "inline-flex whitespace-nowrap",
        inline ? "gap-1.5" : "flex-col items-end @lg:flex-row @lg:gap-1.5",
      )}
    >
      <span>{formatSignedInr(amount)}</span>
      <span>{formatPercent(cost ? (amount / cost) * 100 : null)}</span>
    </span>
  );
}
