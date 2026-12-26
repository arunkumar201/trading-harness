import { RefreshCwIcon } from "lucide-react";
import { useMemo } from "react";

import { useAccountIsSample, useMarkets } from "@/api/queries";
import { ColumnPicker } from "@/components/column-picker";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatSession, formatQuantity, formatTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { COLUMNS } from "./columns";
import { FilterBar } from "./filter-bar";
import { filterItems, listedOn, NO_FILTERS, sortItems, type Filters } from "./screen";
import { SavedScreens } from "./saved-screens";
import { Flows } from "./flows";
import { ScreenerTable } from "./screener-table";
import { useScreen } from "./url-params";
import { useSnapshot } from "./use-snapshot";

export function ScreenerPanel() {
  const { items, flows, meta, loadedAt, error, refreshFailed, refreshing, refresh } = useSnapshot();
  const saidAbove = useAccountIsSample();
  const { filters: asked, sort, change, setSort } = useScreen();

  const sectors = useMemo(
    () => [...new Set(items?.map(({ sector }) => sector).filter(Boolean))].sort(),
    [items],
  );
  // An address can name a sector that no stock is in. It counts as none chosen.
  const filters = useMemo<Filters>(
    () => (asked.sector && !sectors.includes(asked.sector) ? { ...asked, sector: null } : asked),
    [asked, sectors],
  );
  const listed = useMemo(() => listedOn(items ?? [], filters.exchange), [items, filters.exchange]);
  const matches = useMemo(
    () => sortItems(filterItems(items ?? [], filters), sort),
    [items, filters, sort],
  );

  const hasDelivery = useMemo(
    () => items?.some(({ delivery_pct }) => delivery_pct !== null) ?? false,
    [items],
  );

  const hasOthers = useMarkets().length > 0;
  const issues = meta?.issues ?? [];

  if (!items) {
    return error ? (
      <ErrorState error={error} onRetry={refresh} />
    ) : (
      <LoadingState label="Loading the screener" rows={10} />
    );
  }

  return (
    <div data-columns-of="screener" className="@container flex h-full min-h-0 flex-col">
      <FilterBar filters={filters} sectors={sectors} hasDelivery={hasDelivery} onChange={change} />
      <div className="flex min-h-7 shrink-0 flex-wrap items-center gap-x-2 border-b px-3 py-0.5 text-xs">
        <span role="status" className="font-medium">
          {formatQuantity(matches.length)} of {formatQuantity(listed.length)} match
        </span>
        {hasOthers && <span className="text-muted-foreground">Indian shares only</span>}
        {meta?.synthetic && !saidAbove && <SampleBadge />}
        <Flows flows={flows} />
        <span className="ml-auto flex min-w-0 items-center">
          <SavedScreens filters={filters} sort={sort} onOpen={change} />
          <ColumnPicker table="screener" columns={COLUMNS} />
        </span>
      </div>
      {matches.length ? (
        <ScreenerTable
          items={matches}
          sort={sort}
          showExchange={filters.exchange === null}
          onSort={setSort}
        />
      ) : (
        <div className="min-h-0 flex-1">
          <EmptyState
            title={
              listed.length
                ? "No stock matches these filters"
                : items.length
                  ? `The screener has no ${filters.exchange} stocks`
                  : "The screener has no stocks yet"
            }
            action={
              listed.length > 0 && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => change({ ...NO_FILTERS, exchange: filters.exchange })}
                >
                  Clear filters
                </Button>
              )
            }
          >
            {listed.length
              ? !hasDelivery && filters.presets.includes("high_delivery")
                ? "No delivery data is loaded, so that filter matches no stock."
                : "Turn one off or change the text."
              : items.length
                ? "Choose another exchange above."
                : "Refresh once prices have loaded."}
          </EmptyState>
        </div>
      )}
      <div className="flex min-h-8 shrink-0 items-center gap-2 border-t py-0.5 pr-1 pl-3 text-xs text-muted-foreground">
        <span
          className={cn("min-w-0 flex-1", !issues.length && "truncate")}
          title={`Loaded ${formatTime(loadedAt)}.`}
          role={refreshFailed ? "alert" : undefined}
        >
          {refreshFailed && "Refresh failed. "}
          Filters use the close of {formatSession(meta?.as_of ?? loadedAt)}
          {/* In view and not only in the hint: who misses a stock here must learn why. */}
          {issues.map((issue) => `. ${issue}`)}
        </span>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label="Refresh the screener"
          title="Refresh"
          disabled={refreshing}
          onClick={refresh}
        >
          <RefreshCwIcon className={cn(refreshing && "animate-spin")} />
        </Button>
      </div>
    </div>
  );
}
