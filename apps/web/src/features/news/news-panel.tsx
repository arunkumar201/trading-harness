import { useState } from "react";

import { useApi } from "@/api/context";
import { useEvents } from "@/api/queries";
import type { EventsData, WorldEvent } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { EventRow } from "./event-row";
import { CATEGORY_LABELS, HEALTH_LABELS } from "./event-text";

type Category = WorldEvent["category"] | "all";

const isCategory = (value: string): value is Category =>
  value === "all" || Object.hasOwn(CATEGORY_LABELS, value);

export function NewsPanel() {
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
        <SourceLine meta={data.meta} sample={sample} refreshFailed={isRefetchError} />
        <Select value={category} onValueChange={(value) => isCategory(value) && setCategory(value)}>
          <SelectTrigger
            size="sm"
            aria-label="Category"
            className="shrink-0 self-stretch rounded-none border-0 border-l border-border px-2.5 shadow-none focus-visible:ring-0 focus-visible:inset-ring-2 focus-visible:inset-ring-ring data-[size=sm]:h-auto dark:bg-transparent"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent position="popper" align="end">
            <SelectItem value="all">All categories</SelectItem>
            {Object.entries(CATEGORY_LABELS).map(([value, label]) => (
              <SelectItem key={value} value={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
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
    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-0.5 px-3 py-1 text-xs text-muted-foreground">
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
