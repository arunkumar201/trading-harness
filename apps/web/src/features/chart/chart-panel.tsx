import type { UseQueryResult } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef } from "react";

import { ApiError } from "@/api/client";
import {
  useAccount,
  useBarCorrected,
  useBars,
  useEvents,
  useListings,
  useRefreshBars,
} from "@/api/queries";
import type { AccountSnapshot, BarSeries } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { useDisplay } from "@/lib/display";
import { exchangeOf, labelOf, tickerOf } from "@/lib/instrument";
import { useFeed, useFeedStatus, useWatchSymbols } from "@/live/hooks";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { ChartCanvas, type ChartHandle } from "./chart-canvas";
import { ChartHeader } from "./chart-header";
import { newsItems } from "./news-marks";
import { TradeNote } from "./trade-note";
import { backtestMarks, paperActivity } from "./trades";

/** The most the backend sends at once. */
const NEWS_ON_CHART = 100;

/** Candles, indicators, news and paper orders for the selected symbol, moving with live prices. */
export function ChartPanel() {
  // The canvas keeps the texts that it drew, so another number style needs a new one.
  return <StockChart key={useDisplay((state) => state.numbers)} />;
}

function StockChart() {
  const symbol = usePreferences((state) => state.symbol);
  const timeframe = usePreferences((state) => state.timeframe);
  const chart = useRef<ChartHandle>(null);
  const bars = useBars(symbol, timeframe);
  const { data: activity } = useAccount(
    useCallback((account: AccountSnapshot) => paperActivity(account, symbol), [symbol]),
  );
  const asked = useIntents((state) => state.chartTrade);
  const trade = asked?.symbol === symbol ? asked : null;
  const marks = useMemo(() => (trade ? backtestMarks(trade) : undefined), [trade]);
  const marked = useMemo(
    () =>
      marks
        ? {
            levels: activity?.levels ?? [],
            notes: activity?.notes ?? [],
            trades: [...(activity?.trades ?? []), ...marks],
          }
        : activity,
    [activity, marks],
  );
  // When this fails the chart goes on without the marks, and the news panel says what is wrong.
  const events = useEvents(NEWS_ON_CHART, { symbols: [tickerOf(symbol)] }).data;
  const news = useMemo(() => events && newsItems(events), [events]);
  const syntheticFeed = useFeedStatus((status) => status.meta?.synthetic ?? false);
  useWatchSymbols([symbol]);

  // The live candles have a hole where the prices broke off. The backend's bars fill it.
  const recoveries = useFeedStatus((status) => status.recoveries);
  const refreshBars = useRefreshBars();
  useEffect(() => {
    if (recoveries) refreshBars();
  }, [recoveries, refreshBars]);

  const feed = useFeed();
  const barCorrected = useBarCorrected();
  useEffect(
    () =>
      feed.subscribeCorrections((correction) => {
        chart.current?.correct(correction.symbol, correction.bar);
        barCorrected(correction.symbol);
      }),
    [feed, barCorrected],
  );

  const ready = Boolean(bars.data?.bars.length);
  return (
    <section aria-label="Chart" className="flex h-full min-h-0 min-w-0 flex-col bg-card">
      <ChartHeader
        symbol={symbol}
        timeframe={timeframe}
        synthetic={syntheticFeed || (bars.data?.meta.synthetic ?? false)}
        onReset={() => chart.current?.reset()}
        canShow={(drawing) => chart.current?.canShow(drawing) ?? false}
      />
      {ready && bars.data?.label && (
        <p className="shrink-0 border-b px-2 py-0.5 text-xs text-muted-foreground">
          {bars.data.label}
        </p>
      )}
      {ready && bars.isError && <RefreshFailed onRetry={() => void bars.refetch()} />}
      {trade && <TradeNote trade={trade} firstBar={bars.data?.bars[0]?.time} />}
      <div className="relative min-h-0 flex-1 overflow-hidden">
        <ChartCanvas
          ref={chart}
          series={bars.data}
          activity={marked}
          news={news}
          shown={marks}
          hidden={!ready}
        />
        {!ready && (
          <div className="absolute inset-0 overflow-auto">
            <ChartStatus query={bars} />
          </div>
        )}
      </div>
    </section>
  );
}

/** What stands in place of the chart while there are no bars to draw. */
function ChartStatus({ query }: { query: UseQueryResult<BarSeries> }) {
  const symbol = usePreferences((state) => state.symbol);
  const setTimeframe = usePreferences((state) => state.setTimeframe);
  const { error } = query;
  if (error instanceof ApiError && error.code === "unsupported_timeframe") {
    return (
      <EmptyState
        title="This timeframe is not available"
        action={
          <Button size="sm" variant="outline" onClick={() => setTimeframe("1d")}>
            Back to 1D
          </Button>
        }
      >
        {error.message}
      </EmptyState>
    );
  }
  // Not an error to try again: the share is listed, and nobody has its prices.
  if (error instanceof ApiError && error.code === "no_prices")
    return <NoPriceYet symbol={symbol} />;
  if (error) return <ErrorState error={error} onRetry={() => void query.refetch()} />;
  if (query.isPending)
    return <LoadingState label={`Loading the ${labelOf(symbol)} chart`} rows={8} />;
  return (
    <EmptyState title={`No prices for ${labelOf(symbol)} yet`}>
      The data source has no bars for this timeframe. Try another timeframe or symbol.
    </EmptyState>
  );
}

function NoPriceYet({ symbol }: { symbol: string }) {
  const name = useListings([symbol]).data?.listings[0]?.name;
  return (
    <EmptyState title={name || labelOf(symbol)}>
      Listed on {exchangeOf(symbol)}. No price loaded yet
    </EmptyState>
  );
}

function RefreshFailed({ onRetry }: { onRetry: () => void }) {
  return (
    <div role="status" className="flex shrink-0 items-center gap-2 border-b px-2 py-0.5 text-xs">
      <span>Could not refresh the chart. These bars are from earlier.</span>
      <Button size="xs" variant="ghost" onClick={onRetry}>
        Try again
      </Button>
    </div>
  );
}
