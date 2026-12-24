import { useQueryState } from "nuqs";
import { useMemo } from "react";

import { useApi } from "@/api/context";
import { useEvents } from "@/api/queries";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { tickerOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { usePreferences } from "@/workspace/preferences";

import { EventRow } from "./event-row";
import { HEALTH_LABELS } from "./event-text";
import { NewsFilters, type Category, type Severity } from "./news-filters";
import { sectorOf, useNewsSettings } from "./settings";
import { SourceLine } from "./source-line";
import { CATEGORY_PARAM, SEVERITY_PARAM } from "./url-params";

/** News and world events from WorldMonitor, each with the stocks it bears on. */
export function Headlines() {
  const [categoryParam, setCategoryParam] = useQueryState("news_category", CATEGORY_PARAM);
  const [severityParam, setSeverityParam] = useQueryState("news_severity", SEVERITY_PARAM);
  const category = categoryParam ?? "all";
  const severity = severityParam ?? "all";
  const setCategory = (next: Category) => void setCategoryParam(next === "all" ? null : next);
  const setSeverity = (next: Severity) => void setSeverityParam(next === "all" ? null : next);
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
        <div className="flex shrink-0 border-b">
          <SourceLine
            asOf={data.meta.as_of}
            badges={sample ? ["Sample data"] : []}
            refreshFailed={query.isRefetchError}
          >
            <span>
              {data.meta.source}:{" "}
              <span className={cn(data.meta.health !== "ok" && "font-semibold text-foreground")}>
                {HEALTH_LABELS[data.meta.health]}
              </span>
            </span>
            {data.meta.health !== "ok" && data.meta.detail && <span>{data.meta.detail}</span>}
            {data.events.some(({ impacts }) => impacts.length > 0) && (
              <span>Links to stocks are rules, not forecasts</span>
            )}
          </SourceLine>
        </div>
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
