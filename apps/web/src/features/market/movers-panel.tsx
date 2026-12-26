import { PanelRightOpenIcon } from "lucide-react";

import { useAccountIsSample, useMarkets, useOverview } from "@/api/queries";
import type { MarketOverview, Mover } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { NO_FILTERS } from "@/features/screener/screen";
import { useScreen } from "@/features/screener/url-params";
import { formatPrice, formatQuantity, formatSession } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { openDrawer } from "@/workspace/drawer-store";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { ChangePct } from "./change";
import { MARKET_VIEWS, useMarketView } from "./url-params";

const TITLES = { movers: "Gainers and losers", sectors: "Sectors" } as const;

/** What moved most at the last close. A press on a stock opens it on the chart. */
export function MoversPanel() {
  const [view, setView] = useMarketView();
  const { data, error, isRefetchError, refetch } = useOverview();
  const saidAbove = useAccountIsSample();
  const hasOthers = useMarkets().length > 0;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-x-2 border-b px-1.5 py-0.5 text-xs">
        <ToggleGroup
          type="single"
          size="sm"
          spacing={1}
          aria-label="Movers view"
          value={view}
          onValueChange={(value) => {
            // Pressing the open one again gives an empty value. One is always open here.
            const next = MARKET_VIEWS.find((id) => id === value);
            if (next) void setView(next);
          }}
        >
          {MARKET_VIEWS.map((id) => (
            <ToggleGroupItem key={id} value={id} className="h-6 px-2 text-xs text-muted-foreground">
              {TITLES[id]}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        {data?.meta.synthetic && !saidAbove && <SampleBadge label="Sample" className="ml-auto" />}
      </div>
      {data ? (
        <>
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
            {view === "movers" ? (
              <Movers movers={data.movers} />
            ) : (
              <Sectors sectors={data.sectors} />
            )}
          </div>
          <p className="shrink-0 border-t px-3 py-0.5 text-2xs text-muted-foreground">
            {isRefetchError && (
              <span role="alert" className="text-destructive">
                Last refresh failed.{" "}
              </span>
            )}
            {data.meta.as_of
              ? `Change at the close of ${formatSession(data.meta.as_of)}`
              : "No session yet"}
            {hasOthers && ", Indian shares only"}
          </p>
        </>
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading movers" />
      )}
    </div>
  );
}

function Movers({ movers }: { movers: MarketOverview["movers"] }) {
  if (!movers.gainers.length && !movers.losers.length) {
    return (
      <EmptyState title="Nothing moved">
        No stock closed higher or lower than the session before.
      </EmptyState>
    );
  }
  return (
    <>
      <MoverList title="Gainers" movers={movers.gainers} />
      <MoverList title="Losers" movers={movers.losers} />
    </>
  );
}

function MoverList({ title, movers }: { title: string; movers: readonly Mover[] }) {
  const selected = usePreferences((state) => state.symbol);
  const setSymbol = usePreferences((state) => state.setSymbol);
  return (
    <section aria-label={title}>
      <h3 className="px-3 pt-2 pb-0.5 text-2xs font-medium tracking-wider text-muted-foreground uppercase">
        {title}
      </h3>
      {movers.length ? (
        <ul>
          {movers.map(({ symbol, name, close, change_pct }) => (
            <li
              key={symbol}
              className={cn(
                "group relative flex items-center border-b border-border/50 last:border-b-0 hover:bg-accent/70",
                symbol === selected && "bg-accent",
              )}
            >
              {symbol === selected && (
                <span
                  aria-hidden
                  className="absolute inset-y-0 left-0 border-l-[3px] border-primary"
                />
              )}
              <button
                type="button"
                title={name}
                aria-current={symbol === selected || undefined}
                onClick={() => setSymbol(symbol)}
                className="relative grid h-(--row) min-w-0 flex-1 grid-cols-[minmax(0,1fr)_auto_4rem] items-center gap-x-2 pr-1 pl-3 text-left text-xs outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-ring"
              >
                <span className="min-w-0">
                  <span className="sr-only">Show </span>
                  <SymbolName symbol={symbol} className="font-semibold" />
                </span>
                <span className="text-right font-mono tabular-nums">{formatPrice(close)}</span>
                <ChangePct value={change_pct} className="justify-self-end font-mono tabular-nums" />
              </button>
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`Inspect ${labelOf(symbol)}`}
                title="Inspect details"
                onClick={() => openDrawer("symbol", symbol)}
                className="mr-1.5 text-muted-foreground opacity-65 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
              >
                <PanelRightOpenIcon aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-3 py-1 text-xs text-muted-foreground">None at this close.</p>
      )}
    </section>
  );
}

/** A press on a sector lists its stocks in the screener. */
function Sectors({ sectors }: { sectors: MarketOverview["sectors"] }) {
  const { change } = useScreen();
  const openPanel = useIntents((state) => state.openPanel);
  if (!sectors.length) {
    return <EmptyState title="No sectors">No stock has a sector in the price data.</EmptyState>;
  }
  const ranked = sectors.toSorted((a, b) => b.change_pct - a.change_pct);
  const largest = Math.max(...ranked.map(({ change_pct }) => Math.abs(change_pct)));
  return (
    <ul aria-label="Sectors" className="py-1">
      {ranked.map(({ sector, change_pct, members }) => (
        <li key={sector}>
          <button
            type="button"
            title={`Average of ${formatQuantity(members)} ${members === 1 ? "stock" : "stocks"}. Press to list them in the screener.`}
            onClick={() => {
              change({ ...NO_FILTERS, sector });
              openPanel("screener");
            }}
            className="grid h-(--row) w-full grid-cols-[minmax(0,1fr)_4rem_4.75rem] items-center gap-x-2 px-3 text-left text-xs outline-none hover:bg-accent focus-visible:inset-ring-2 focus-visible:inset-ring-ring"
          >
            <span className="truncate">
              <span className="sr-only">Show the stocks of</span> {sector}
            </span>
            <Bar share={largest ? change_pct / largest : 0} />
            <ChangePct value={change_pct} className="justify-self-end" />
          </button>
        </li>
      ))}
    </ul>
  );
}

/** From the middle to the right for a gain and to the left for a loss. The number says the same. */
function Bar({ share }: { share: number }) {
  const width = `${Math.abs(share) * 50}%`;
  return (
    <span aria-hidden className="relative h-1.5 bg-muted">
      <span
        className={cn("absolute inset-y-0", share < 0 ? "right-1/2 bg-down" : "left-1/2 bg-up")}
        style={{ width }}
      />
    </span>
  );
}
