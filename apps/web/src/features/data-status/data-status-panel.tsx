import type { ReactNode } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useBars, useEvents, useOverview } from "@/api/queries";
import type { DataMeta } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatDateTime } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { FEED_WORD, HEALTH_WORD } from "@/lib/status-words";
import { useFeedStatus, useWatchSymbols } from "@/live/hooks";
import { usePreferences } from "@/workspace/preferences";

/**
 * Where the data on screen comes from, how old it is and what is wrong with it. Each part asks for
 * itself, so one source that fails doesn't hide the others.
 */
export function DataStatusPanel() {
  return (
    // Often nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
    <div
      role="region"
      aria-label="Data status"
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      className="@container h-full overflow-y-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
    >
      <ul className="@2xl:grid @2xl:grid-cols-2">
        <LivePrices />
        <DailyPrices />
        <StockHistory />
        <News />
      </ul>
    </div>
  );
}

function LivePrices() {
  const state = useFeedStatus((status) => status.state);
  const detail = useFeedStatus((status) => status.detail);
  const meta = useFeedStatus((status) => status.meta);
  // The feed has a state only while something is watched, and this can be the only open panel.
  const symbol = usePreferences((preferences) => preferences.symbol);
  useWatchSymbols([symbol]);
  return (
    <Source title="Live prices" state={FEED_WORD[state]} sample={meta?.synthetic}>
      {meta && <p>{meta.source}</p>}
      {detail && <p>{detail}</p>}
    </Source>
  );
}

function DailyPrices() {
  const { data, error, isRefetchError, refetch } = useOverview();
  return (
    <Source title="Daily prices" {...metaProps(data?.meta)}>
      <Answer
        loaded={data !== undefined}
        error={error}
        old={isRefetchError}
        onRetry={() => void refetch()}
      >
        {data && <MetaLines meta={data.meta} />}
      </Answer>
    </Source>
  );
}

function StockHistory() {
  const symbol = usePreferences((state) => state.symbol);
  const { data, error, isRefetchError, refetch } = useBars(symbol, "1d");
  return (
    <Source title={`Price history of ${labelOf(symbol)}`} {...metaProps(data?.meta)}>
      <Answer
        loaded={data !== undefined}
        error={error}
        old={isRefetchError}
        onRetry={() => void refetch()}
      >
        {data && (data.bars.length ? <MetaLines meta={data.meta} /> : <p>It has no prices.</p>)}
      </Answer>
    </Source>
  );
}

function News() {
  const sample = useApi().kind === "sample";
  const { data, error, isRefetchError, refetch } = useEvents(50);
  const meta = data?.meta;
  return (
    <Source title="News and events" state={meta && HEALTH_WORD[meta.health]} sample={sample}>
      <Answer
        loaded={data !== undefined}
        error={error}
        old={isRefetchError}
        onRetry={() => void refetch()}
      >
        {meta && (
          <>
            <p>{meta.source}</p>
            {meta.as_of && <p>Updated {formatAsOf(meta.as_of)}</p>}
            {meta.detail && <p>{meta.detail}</p>}
          </>
        )}
      </Answer>
    </Source>
  );
}

/** A plain date has no time of day, and showing one would invent it. */
const formatAsOf = (value: string): string =>
  value.includes("T") ? formatDateTime(value) : formatDate(value);

const metaProps = (meta: DataMeta | undefined) => ({
  state: meta && (meta.as_of ? `Up to ${formatDate(meta.as_of)}` : "No date given"),
  sample: meta?.synthetic,
});

function MetaLines({ meta }: { meta: DataMeta }) {
  return (
    <>
      <p>{meta.source}</p>
      <p>
        {meta.adjusted ? "Adjusted for splits and bonuses" : "Not adjusted for splits and bonuses"}
      </p>
      {meta.issues.length > 0 && (
        <ul aria-label="To know" className="list-disc pl-4 text-foreground">
          {meta.issues.map((issue) => (
            <li key={issue}>{issue}</li>
          ))}
        </ul>
      )}
    </>
  );
}

function Source({
  title,
  state,
  sample = false,
  children,
}: {
  title: string;
  state?: string | undefined;
  sample?: boolean | undefined;
  children: ReactNode;
}) {
  return (
    <li className="border-b px-3 py-2">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5">
        <h3 className="font-medium">{title}</h3>
        <span className="flex items-center gap-2">
          {state}
          {sample && <SampleBadge />}
        </span>
      </div>
      <div className="text-xs break-words text-muted-foreground">{children}</div>
    </li>
  );
}

function Answer({
  loaded,
  error,
  old,
  onRetry,
  children,
}: {
  loaded: boolean;
  error: unknown;
  /** An answer is shown, but asking again failed. */
  old: boolean;
  onRetry: () => void;
  children: ReactNode;
}) {
  if (!loaded && !error) return <p role="status">Loading</p>;
  return (
    <>
      {children}
      {error !== null && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-destructive">
          {old && "Last refresh failed. "}
          {errorMessage(error)}
          <Button size="xs" variant="outline" className="text-foreground" onClick={onRetry}>
            Try again
          </Button>
        </div>
      )}
    </>
  );
}
