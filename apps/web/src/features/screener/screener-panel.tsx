import { RefreshCwIcon } from "lucide-react";
import { useMemo, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatQuantity, formatTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { FilterBar } from "./filter-bar";
import { filterItems, listedOn, NO_FILTERS, sortItems, type Filters, type Sort } from "./screen";
import { ScreenerTable } from "./screener-table";
import { useSnapshot } from "./use-snapshot";

export function ScreenerPanel() {
  const { items, meta, loadedAt, error, refreshFailed, refreshing, refresh } = useSnapshot();
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [sort, setSort] = useState<Sort>({ key: "change_pct", descending: true });

  const sectors = useMemo(
    () => [...new Set(items?.map(({ sector }) => sector).filter(Boolean))].sort(),
    [items],
  );
  const listed = useMemo(() => listedOn(items ?? [], filters.exchange), [items, filters.exchange]);
  const matches = useMemo(
    () => sortItems(filterItems(items ?? [], filters), sort),
    [items, filters, sort],
  );

  if (!items) {
    return error ? (
      <ErrorState error={error} onRetry={refresh} />
    ) : (
      <LoadingState label="Loading the screener" rows={10} />
    );
  }

  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <FilterBar
        filters={filters}
        sectors={sectors}
        onChange={(next, nextSort) => {
          setFilters(next);
          if (nextSort) setSort(nextSort);
        }}
      />
      <div className="flex min-h-7 shrink-0 flex-wrap items-center gap-x-2 border-b px-3 py-0.5 text-xs">
        <span role="status" className="font-medium">
          {formatQuantity(matches.length)} of {formatQuantity(listed.length)} match
        </span>
        {meta?.synthetic && <SampleBadge />}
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
                  onClick={() => setFilters({ ...NO_FILTERS, exchange: filters.exchange })}
                >
                  Clear filters
                </Button>
              )
            }
          >
            {listed.length
              ? "Turn one off or change the text."
              : items.length
                ? "Choose another exchange above."
                : "Refresh once prices have loaded."}
          </EmptyState>
        </div>
      )}
      <div className="flex min-h-8 shrink-0 items-center gap-2 border-t py-0.5 pr-1 pl-3 text-xs text-muted-foreground">
        <span className="min-w-0 flex-1" role={refreshFailed ? "alert" : undefined}>
          {refreshFailed && "Refresh failed. "}
          Filters and order use prices from {formatDate(meta?.as_of ?? loadedAt)}, loaded{" "}
          {formatTime(loadedAt)}.{meta?.issues.map((issue) => ` ${issue}`)}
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
