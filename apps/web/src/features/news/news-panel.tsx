import { useMemo, useState } from "react";

import { useApi } from "@/api/context";
import { useEvents } from "@/api/queries";
import type { EventsData } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatDateTime } from "@/lib/format";
import { tickerOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { usePreferences } from "@/workspace/preferences";

import { EventRow } from "./event-row";
import { HEALTH_LABELS } from "./event-text";
import { NewsFilters, type Category, type Severity } from "./news-filters";
import { sectorOf, useNewsSettings } from "./settings";

export function NewsPanel() {
  const [category, setCategory] = useState<Category>("all");
  const [severity, setSeverity] = useState<Severity>("all");
  const { stocks, setStocks } = useNewsSettings();
  const watchlist = usePreferences((state) => state.watchlist);
  // Sorted, so moving a stock up in the watchlist doesn't ask for the news again.
  const mine = useMemo(() => [...new Set(watchlist.map(tickerOf))].sort(), [watchlist]);
  const query = useEvents(50, {
    symbols: stocks === "mine" ? mine : undefined,
    sector: sectorOf(stocks),
    category: category === "all" ? undefined : category,
    severity: severity === "all" ? undefined : severity,
  });
  const sample = useApi().kind === "sample";
  const filtered = stocks !== "all" || category !== "all" || severity !== "all";
  const showAll = () => {
    setStocks("all");
    setCategory("all");
    setSeverity("all");
  };

  const { data } = query;
  const connected = data && data.meta.health !== "not_configured";
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <NewsFilters
        category={category}
        onCategory={setCategory}
        severity={severity}
        onSeverity={setSeverity}
      />
      {data && (connected || data.events.length > 0) && (
        <SourceLine meta={data.meta} sample={sample} refreshFailed={query.isRefetchError} />
      )}
      {data?.events.length ? (
        <ul aria-label="News" className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          {data.events.map((event) => (
            <EventRow key={event.id} event={event} />
          ))}
        </ul>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto">
          {stocks === "mine" && !mine.length ? (
            <EmptyState title="Your watchlist is empty" action={<ShowAll onClick={showAll} />}>
              Add stocks to the watchlist to read only their news.
            </EmptyState>
          ) : (
            <NoEvents query={query} filtered={filtered} onShowAll={showAll} />
          )}
        </div>
      )}
    </div>
  );
}

/** A plain date has no time of day, and showing one would invent it. */
const formatAsOf = (value: string): string =>
  value.includes("T") ? formatDateTime(value) : formatDate(value);

function SourceLine({
  meta,
  sample,
  refreshFailed,
}: {
  meta: EventsData["meta"];
  sample: boolean;
  refreshFailed: boolean;
}) {
  return (
    <div className="flex min-w-0 shrink-0 flex-wrap items-center gap-x-2 gap-y-0.5 border-b px-3 py-1 text-xs text-muted-foreground">
      <span>
        {meta.source}:{" "}
        <span className={cn(meta.health !== "ok" && "font-semibold text-foreground")}>
          {HEALTH_LABELS[meta.health]}
        </span>
      </span>
      {meta.as_of && <span>Updated {formatAsOf(meta.as_of)}</span>}
      {meta.health !== "ok" && meta.detail && <span>{meta.detail}</span>}
      {refreshFailed && <span role="alert">Last refresh failed. These may be old.</span>}
      {sample && <SampleBadge />}
    </div>
  );
}

const ShowAll = ({ onClick }: { onClick: () => void }) => (
  <Button size="sm" variant="outline" onClick={onClick}>
    Show all news
  </Button>
);

/** What stands in place of the list while there is nothing in it. */
function NoEvents({
  query: { data, error, refetch },
  filtered,
  onShowAll,
}: {
  query: ReturnType<typeof useEvents>;
  filtered: boolean;
  onShowAll: () => void;
}) {
  const retry = () => void refetch();
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={retry} />
    ) : (
      <LoadingState label="Loading news" rows={8} />
    );
  }
  if (data.meta.health === "not_configured") {
    return (
      <EmptyState title="WorldMonitor isn't connected">
        <p>News and world events come from WorldMonitor.</p>
        {data.meta.detail && <p className="break-words">{data.meta.detail}</p>}
      </EmptyState>
    );
  }
  if (filtered) {
    return (
      <EmptyState title="No news fits these filters" action={<ShowAll onClick={onShowAll} />} />
    );
  }
  return (
    <EmptyState
      title={data.meta.health === "ok" ? "No news right now" : "News isn't coming through"}
      action={
        <Button size="sm" variant="outline" onClick={retry}>
          Check again
        </Button>
      }
    >
      This panel looks for new items every two minutes.
    </EmptyState>
  );
}
