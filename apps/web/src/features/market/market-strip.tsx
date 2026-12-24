import type { ReactNode } from "react";

import { errorMessage } from "@/api/client";
import { useAccountIsSample, useOverview, useRegime } from "@/api/queries";
import type { MarketOverview, MarketRegime } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatPercent, formatQuantity } from "@/lib/format";

import { ChangePct } from "./change";

const STATE: Record<MarketRegime["state"], string> = {
  bullish: "Bullish",
  bearish: "Bearish",
  sideways: "Sideways",
  volatile: "Volatile",
  unknown: "Not known yet",
};

const STATE_BADGE: Record<MarketRegime["state"], "up" | "down" | "warning" | "secondary"> = {
  bullish: "up",
  bearish: "down",
  sideways: "secondary",
  volatile: "warning",
  unknown: "secondary",
};

/** The whole market in one row: what it has been doing, its index, its breadth and its sectors. */
export function MarketStrip() {
  const regime = useRegime();
  const overview = useOverview();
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

/** By fixed rules on past closes. Not a forecast. */
function Regime({ regime, failed }: { regime: MarketRegime; failed: boolean }) {
  const { state, sessions, trend_pct, volatility_pct, usual_volatility_pct } = regime;
  const known = state !== "unknown";
  return (
    <dl aria-label="Market regime" className="flex items-center gap-x-5">
      <Figure
        name="Market"
        note={
          known
            ? "By fixed rules on past closes. Not a forecast."
            : `Only ${formatQuantity(sessions)} sessions of history, too few to tell.`
        }
      >
        <Badge variant={STATE_BADGE[state]} className="h-5 px-1.5 text-2xs font-semibold">
          {STATE[state]}
          {!known && ` (${formatQuantity(sessions)} sessions, too few)`}
        </Badge>
      </Figure>
      {known && (
        <>
          <Figure name="Trend" note="Against the 100-session average of the index.">
            <ChangePct value={trend_pct} />
          </Figure>
          <Figure
            name="Volatility"
            note={`Usually ${formatPercent(usual_volatility_pct, { signed: false })}.`}
            wideOnly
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
      <Figure name="Unchanged" wideOnly>
        {formatQuantity(breadth.unchanged)}
      </Figure>
      {best && worst && best !== worst && (
        <>
          <Figure name={`Best: ${best.sector}`} wideOnly>
            <ChangePct value={best.change_pct} />
          </Figure>
          <Figure name={`Worst: ${worst.sector}`} wideOnly>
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

function Figure({
  name,
  note,
  wideOnly = false,
  className,
  children,
}: {
  name: string;
  note?: string;
  wideOnly?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div title={note} className={wideOnly ? "hidden gap-1.5 min-[1440px]:flex" : "flex gap-1.5"}>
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
