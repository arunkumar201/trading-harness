import { useId } from "react";

import { useAccount, useCan } from "@/api/queries";
import type { AccountSnapshot, Position } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SamplePricesBadge } from "@/components/sample-prices-badge";
import { formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { useWatchSymbols } from "@/live/hooks";

import { TotalsBar } from "./live-cells";
import { PositionRow } from "./position-row";

// Defined once, so a change in cash or orders does not re-render this panel.
const selectPositions = (account: AccountSnapshot) => account.positions;

export function PositionsPanel() {
  const { data: positions, isError, error, refetch } = useAccount(selectPositions);
  if (positions) return <PositionsTable positions={positions} />;
  if (isError) return <ErrorState error={error} onRetry={() => void refetch()} />;
  return <LoadingState label="Loading positions" />;
}

function PositionsTable({ positions }: { positions: Position[] }) {
  const noteId = useId();
  const canTrade = useCan("trader");
  useWatchSymbols(positions.map((position) => position.symbol));

  if (!positions.length) {
    return (
      <EmptyState title="You hold no shares yet">
        {canTrade && "Buy with the order ticket. "}All money here is paper money.
      </EmptyState>
    );
  }

  const locked = positions.filter((item) => item.sellable_quantity < item.quantity);
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-auto">
        <table className="data-table">
          <caption className="sr-only">Shares you hold on paper</caption>
          <thead>
            <tr>
              <th scope="col">Symbol</th>
              <th scope="col" className="num hidden @lg:table-cell">
                Quantity
              </th>
              <th scope="col" className="num hidden @lg:table-cell">
                Average
              </th>
              <th scope="col" className="num hidden @xs:table-cell">
                Last
              </th>
              <th scope="col" className="num hidden @xl:table-cell">
                Value
              </th>
              <th scope="col" className="num">
                P&L
              </th>
              {canTrade && (
                <th scope="col">
                  <span className="sr-only">Sell</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {positions.map((position) => (
              <PositionRow
                key={position.symbol}
                position={position}
                noteId={noteId}
                canTrade={canTrade}
              />
            ))}
          </tbody>
        </table>
        {locked.length > 0 && (
          <p id={noteId} className="px-2.5 py-2 text-xs text-muted-foreground">
            Shares bought today can be sold from the next session (T+1). Can be sold now:{" "}
            {locked
              .map(
                ({ symbol, quantity, sellable_quantity }) =>
                  `${labelOf(symbol)} ${formatQuantity(sellable_quantity)} of ${formatQuantity(quantity)}`,
              )
              .join(", ")}
            .
          </p>
        )}
      </div>
      <div className="flex items-center justify-between border-t">
        <TotalsBar positions={positions} />
        <SamplePricesBadge className="mr-1.5 ml-auto" />
        <SampleBadge label="Paper money" className="mr-2.5" />
      </div>
    </div>
  );
}
