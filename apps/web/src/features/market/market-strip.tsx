import type { ReactNode } from "react";

import { errorMessage } from "@/api/client";
import { useAccountIsSample, useIndices, useOverview, useRegime } from "@/api/queries";
import type { IndexLevel, MarketOverview, MarketRegime } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatPercent, formatPrice, formatQuantity } from "@/lib/format";
import { cn } from "@/lib/utils";
import { usePreferences } from "@/workspace/preferences";

import { ChangePct } from "./change";

const STATE: Record<MarketRegime["state"], string> = {
  bullish: "Bullish",
  bearish: "Bearish",
  sideways: "Sideways",
  volatile: "Volatile",
  unknown: "Not known yet",
};

/** The whole market in one row: what it has been doing, its index, its breadth and its sectors. */
export function MarketStrip() {
  const regime = useRegime();
  const overview = useOverview();
  const indices = useIndices();
  const saidAbove = useAccountIsSample();
  const meta = overview.data?.meta ?? regime.data?.meta;
  return (
    <section
      aria-label="Market summary"
      className="flex min-h-7 shrink-0 flex-wrap items-center gap-x-5 gap-y-0.5 border-b bg-card px-3 py-0.5 text-xs lg:h-7 lg:flex-nowrap lg:overflow-hidden lg:py-0 lg:whitespace-nowrap"
    >
      {regime.data ? (
        <Regime regime={regime.data} failed={regime.isRefetchError} />
      ) : (
        <Missing what="Market regime" error={regime.error} onRetry={() => void regime.refetch()} />
      )}
      {indices.data ? (
        <Indices indices={indices.data.indices} failed={indices.isRefetchError} />
      ) : (
        <Missing what="Index" error={indices.error} onRetry={() => void indices.refetch()} />
      )}
      {overview.data ? (
        <Overview overview={overview.data} failed={overview.isRefetchError} />
      ) : (
        <Missing
          what="Market summary"
          error={overview.error}
          onRetry={() => void overview.refetch()}
        />
      )}
      <span className="ml-auto flex shrink-0 items-center gap-2 text-muted-foreground max-lg:order-1">
        {meta && (meta.as_of ? `Close of ${formatDate(meta.as_of)}` : "No session yet")}
        {meta?.synthetic && !saidAbove && <SampleBadge label="Sample" />}
      </span>
    </section>
  );
}

/** Each index with its level and change. A press opens its chart. */
function Indices({ indices, failed }: { indices: readonly IndexLevel[]; failed: boolean }) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  if (!indices.length) return <span className="text-muted-foreground">No index data</span>;
  return (
    <ul aria-label="Market indices" className="flex items-center gap-x-5">
      {indices.map(({ symbol, name, date, level, change_pct, source, synthetic }) => (
        <li key={symbol}>
          <button
            type="button"
            title={`${source}. Close of ${formatDate(date)}. Press to see its chart.`}
            onClick={() => setSymbol(symbol)}
            className="flex items-center gap-1.5 rounded-xs outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span className="text-muted-foreground">{name}</span>
            <span className="font-semibold">{formatPrice(level)}</span>
            <ChangePct value={change_pct} className="font-semibold" />
            {/* Its own mark, whatever the page says above: a level could pass for a real one. */}
            {synthetic && <SampleBadge label="Sample" className="h-4" />}
          </button>
        </li>
      ))}
      {failed && (
        <li role="alert" className="text-destructive">
          Last refresh failed. This may be old.
        </li>
      )}
    </ul>
  );
}

/** By fixed rules on past closes. Not a forecast. */
function Regime({ regime, failed }: { regime: MarketRegime; failed: boolean }) {
  const { state, index, sessions, trend_pct, volatility_pct, usual_volatility_pct } = regime;
  const known = state !== "unknown";
  return (
    <dl aria-label="Market regime" className="flex items-center gap-x-5">
      <Figure
        name="Market"
        note={
          known
            ? `By fixed rules on past closes of ${index}. Not a forecast.`
            : `Only ${formatQuantity(sessions)} sessions of history, too few to tell.`
        }
      >
        {STATE[state]}
        <span className="font-normal text-muted-foreground lg:max-2xl:sr-only"> by {index}</span>
        {!known && (
          <span className="font-normal text-muted-foreground">
            {" "}
            ({formatQuantity(sessions)} sessions, too few)
          </span>
        )}
      </Figure>
      {known && (
        <>
          <Figure name="Trend" note="Against the 100-session average of the index.">
            <ChangePct value={trend_pct} />
          </Figure>
          <Figure
            name="Volatility"
            note={`Usually ${formatPercent(usual_volatility_pct, { signed: false })}.`}
            from="wide"
          >
            {formatPercent(volatility_pct, { signed: false })}
          </Figure>
        </>
      )}
      {failed && <Old />}
    </dl>
  );
}

function Overview({ overview, failed }: { overview: MarketOverview; failed: boolean }) {
  const { breadth, index, sectors } = overview;
  const ranked = sectors.toSorted((a, b) => b.change_pct - a.change_pct);
  const best = ranked[0];
  const worst = ranked.at(-1);
  const change = lastChange(index.points);
  return (
    <dl
      aria-label="Market today"
      className="flex flex-wrap items-center gap-x-5 max-lg:order-2 lg:flex-nowrap"
    >
      <Figure
        name="Universe index"
        from="wide"
        note={
          change === null
            ? "Needs two sessions of prices."
            : `${index.name}. The stocks of this app, not NSE's or BSE's own index.`
        }
      >
        <ChangePct value={change} />
        {change === null && <span className="sr-only"> Needs two sessions of prices.</span>}
      </Figure>
      <Figure name="Advances" className="text-up">
        {formatQuantity(breadth.advances)}
      </Figure>
      <Figure name="Declines" className="text-down">
        {formatQuantity(breadth.declines)}
      </Figure>
      <Figure name="Unchanged" from="wide">
        {formatQuantity(breadth.unchanged)}
      </Figure>
      {best && worst && best !== worst && (
        <>
          <Figure name={`Best: ${best.sector}`} from="widest">
            <ChangePct value={best.change_pct} />
          </Figure>
          <Figure name={`Worst: ${worst.sector}`} from="widest">
            <ChangePct value={worst.change_pct} />
          </Figure>
        </>
      )}
      {failed && <Old />}
    </dl>
  );
}

/** From the last close to the one before it, in percent. Null with fewer than two. */
function lastChange(points: MarketOverview["index"]["points"]): number | null {
  const now = points.at(-1)?.value;
  const before = points.at(-2)?.value;
  return now === undefined || !before ? null : ((now - before) / before) * 100;
}

const SHOWN_FROM = {
  wide: "max-[1440px]:hidden",
  widest: "max-[1900px]:hidden",
} as const;

function Figure({
  name,
  note,
  from,
  className,
  children,
}: {
  name: string;
  note?: string;
  /** The window it needs. The row is one line there, and would cut off its end. */
  from?: keyof typeof SHOWN_FROM;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div title={note} className={cn("flex gap-1.5", from && SHOWN_FROM[from])}>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className={`font-semibold ${className ?? ""}`}>{children}</dd>
    </div>
  );
}

const Old = () => (
  <div>
    <dt className="sr-only">State</dt>
    <dd role="alert" className="text-destructive">
      Last refresh failed. This may be old.
    </dd>
  </div>
);

function Missing({
  what,
  error,
  onRetry,
}: {
  what: string;
  error: Error | null;
  onRetry: () => void;
}) {
  if (!error) {
    return (
      <span role="status" className="text-muted-foreground">
        Loading {what.toLowerCase()}
      </span>
    );
  }
  return (
    <span role="alert" title={errorMessage(error)} className="flex items-center gap-2">
      {what} didn&apos;t load.
      <Button size="xs" variant="outline" className="h-5" onClick={onRetry}>
        Try again
      </Button>
    </span>
  );
}
