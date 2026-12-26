import { useQueryState } from "nuqs";
import { useCallback, useId, useMemo } from "react";

import { useAccount } from "@/api/queries";
import type { AccountSnapshot } from "@/api/types";
import { useColumns } from "@/components/column-picker";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SortHeader } from "@/components/sort-header";
import { formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { rupeesFor, wholeEquity } from "@/lib/purse";
import { cn } from "@/lib/utils";
import { useWatchSymbols } from "@/live/hooks";
import { useMediaQuery } from "@/workspace/use-media-query";

import { AccountSummary } from "../account/account-figures";
import { percentOf, toPaise } from "../account/paise";
import { HOLDINGS_SORT_PARAM } from "../url-params";
import { holdingClass, shownHoldings, sortHoldings } from "./columns";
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
  const chosen = useColumns("holdings");
  const columns = useMemo(() => shownHoldings(chosen), [chosen]);
  const [sort, setSort] = useQueryState("holdings_sort", HOLDINGS_SORT_PARAM);
  const { total } = account;
  const rupees = useCallback((currency: string) => rupeesFor({ total }, currency) ?? 0, [total]);
  const rows = useMemo(() => sortHoldings(positions, sort, rupees), [positions, sort, rupees]);
  const whole = toPaise(wholeEquity(account));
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
              <SortHeader
                id="symbol"
                label="Symbol"
                isText
                sort={sort}
                onSort={(next) => void setSort(next)}
              />
              {columns.map((column) => {
                const className = holdingClass(column, chosen !== null);
                const { key, label, title, sortBy } = column;
                return sortBy ? (
                  <SortHeader
                    key={key}
                    id={key}
                    label={label}
                    title={title}
                    sort={sort}
                    onSort={(next) => void setSort(next)}
                    className={className}
                  />
                ) : (
                  <th key={key} scope="col" title={title} data-column={key} className={className}>
                    {label}
                  </th>
                );
              })}
              <th scope="col">
                <span className="sr-only">Sell</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((position) => (
              <PositionRow
                key={position.symbol}
                position={position}
                share={percentOf(toPaise(position.market_value) * rupees(position.currency), whole)}
                columns={columns}
                isChosen={chosen !== null}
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
