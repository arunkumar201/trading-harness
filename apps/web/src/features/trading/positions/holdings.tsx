import { useId } from "react";

import { useAccount } from "@/api/queries";
import type { AccountSnapshot } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { useWatchSymbols } from "@/live/hooks";
import { useMediaQuery } from "@/workspace/use-media-query";

import { AccountSummary } from "../account/account-figures";
import { TotalsBar } from "./live-cells";
import { PositionRow } from "./position-row";

/** The shares held on paper, at live prices. */
export function Holdings() {
  const { data: account, isError, isRefetchError, error, refetch } = useAccount();
  // The account strip has no room for all the figures in a narrow window, so they stand here.
  const wide = useMediaQuery("(min-width: 1024px)");
  if (account) {
    return (
      <div className={cn("flex h-full min-h-0 flex-col", !wide && "overflow-y-auto")}>
        {isRefetchError && (
          <p role="alert" className="border-b px-2.5 py-1 text-xs text-destructive">
            Last refresh failed. The shares below are from earlier.
          </p>
        )}
        {!wide && <AccountSummary account={account} />}
        <div className={cn("min-h-0 flex-1", !wide && "flex-none")}>
          <PositionsTable account={account} />
        </div>
        {wide && account.positions.length > 0 && <TotalsBar account={account} />}
      </div>
    );
  }
  if (isError) return <ErrorState error={error} onRetry={() => void refetch()} />;
  return <LoadingState label="Loading positions" />;
}

function PositionsTable({ account }: { account: AccountSnapshot }) {
  const { positions } = account;
  const noteId = useId();
  useWatchSymbols(positions.map((position) => position.symbol));

  if (!positions.length) {
    return (
      <EmptyState title="You hold no shares yet">
        Buy with the order ticket. All money here is paper money.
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
              <th scope="col" className="num hidden @3xl:table-cell">
                Invested
              </th>
              <th scope="col" className="num hidden @xl:table-cell">
                Value
              </th>
              <th scope="col" className="num">
                P&L
              </th>
              <th scope="col" className="num hidden @3xl:table-cell">
                Of equity
              </th>
              <th scope="col">
                <span className="sr-only">Sell</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {positions.map((position) => (
              <PositionRow
                key={position.symbol}
                position={position}
                equity={account.equity}
                noteId={noteId}
              />
            ))}
          </tbody>
        </table>
        {locked.length > 0 && (
          <p id={noteId} className="px-2.5 py-2 text-xs text-muted-foreground">
            Shares bought today can be sold from the next session (T+1). Shares in a waiting sell
            order can&apos;t be sold twice. Can be sold now:{" "}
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
    </div>
  );
}
