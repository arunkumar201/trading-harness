import { useState } from "react";

import { useApi } from "@/api/context";
import { useEvents } from "@/api/queries";
import type { EventsData, WorldEvent } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { BarSelect } from "./bar-select";
import { EventRow } from "./event-row";
import { CATEGORY_LABELS, HEALTH_LABELS } from "./event-text";
import { SourceLine } from "./source-line";

type Category = WorldEvent["category"] | "all";

const CATEGORIES = { all: "All categories", ...CATEGORY_LABELS };

const isCategory = (value: string): value is Category =>
  value === "all" || Object.hasOwn(CATEGORY_LABELS, value);

/** News and world events from WorldMonitor. */
export function Headlines() {
  const { data, error, isRefetchError, refetch } = useEvents(50);
  const sample = useApi().kind === "sample";
  const [category, setCategory] = useState<Category>("all");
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

  const events = data.events.filter((event) => category === "all" || event.category === category);
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <div className="flex min-h-8 shrink-0 items-center border-b">
        <SourceLine
          asOf={data.meta.as_of}
          badges={sample ? ["Sample data"] : []}
          refreshFailed={isRefetchError}
        >
          <span>
            {data.meta.source}:{" "}
            <span className={cn(data.meta.health !== "ok" && "font-semibold text-foreground")}>
              {HEALTH_LABELS[data.meta.health]}
            </span>
          </span>
          {data.meta.health !== "ok" && data.meta.detail && <span>{data.meta.detail}</span>}
        </SourceLine>
        <BarSelect
          label="Category"
          value={category}
          options={CATEGORIES}
          onChange={(value) => isCategory(value) && setCategory(value)}
        />
      </div>
      {events.length ? (
        <ul aria-label="News" className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          {events.map((event) => (
            <EventRow key={event.id} event={event} />
          ))}
        </ul>
      ) : (
        <div className="min-h-0 flex-1">
          <NoEvents data={data} onShowAll={() => setCategory("all")} onRetry={retry} />
        </div>
      )}
    </div>
  );
}

function NoEvents({
  data,
  onShowAll,
  onRetry,
}: {
  data: EventsData;
  onShowAll: () => void;
  onRetry: () => void;
}) {
  if (data.events.length) {
    return (
      <EmptyState
        title="Nothing in this category"
        action={
          <Button size="sm" variant="outline" onClick={onShowAll}>
            Show all categories
          </Button>
        }
      />
    );
  }
  return (
    <EmptyState
      title={data.meta.health === "ok" ? "No news right now" : "News isn't coming through"}
      action={
        <Button size="sm" variant="outline" onClick={onRetry}>
          Check again
        </Button>
      }
    >
      This panel looks for new items every two minutes.
    </EmptyState>
  );
}
