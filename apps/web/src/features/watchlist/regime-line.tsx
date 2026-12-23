import type { ReactNode } from "react";

import { errorMessage } from "@/api/client";
import { useRegime } from "@/api/queries";
import type { MarketRegime } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatPercent, formatQuantity } from "@/lib/format";

const STATE: Record<MarketRegime["state"], string> = {
  bullish: "Bullish",
  bearish: "Bearish",
  sideways: "Sideways",
  volatile: "Volatile",
  unknown: "Not known yet",
};

/** What the whole market has been doing, by fixed rules on past closes. */
export function RegimeLine() {
  const { data, error, isRefetchError, refetch } = useRegime();
  return (
    <section
      aria-label="Market regime"
      className="flex shrink-0 flex-col gap-0.5 border-b px-3 py-1 text-xs"
    >
      {data ? (
        <>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <p>
              <span className="text-muted-foreground">Market</span>{" "}
              <span className="font-semibold">{STATE[data.state]}</span>
            </p>
            <p className="text-muted-foreground">
              {data.meta.as_of ? `Close of ${formatDate(data.meta.as_of)}` : "No session yet"}
            </p>
            {data.meta.synthetic && <SampleBadge label="Sample" className="ml-auto" />}
          </div>
          {data.state === "unknown" ? (
            <p className="text-muted-foreground">
              There {data.sessions === 1 ? "is" : "are"} only {formatQuantity(data.sessions)}{" "}
              {data.sessions === 1 ? "session" : "sessions"} of history, too few to tell.
            </p>
          ) : (
            <dl className="flex flex-wrap gap-x-3">
              <Figure name="Trend">
                {formatPercent(data.trend_pct)}
                <span className="sr-only"> against the index&apos;s 100-session average</span>
              </Figure>
              <Figure name="Volatility">
                {formatPercent(data.volatility_pct, { signed: false })}{" "}
                <span className="font-normal text-muted-foreground">
                  (usually {formatPercent(data.usual_volatility_pct, { signed: false })})
                </span>
              </Figure>
            </dl>
          )}
          {isRefetchError && (
            <p role="alert" className="text-destructive">
              Last refresh failed. This may be old.
            </p>
          )}
        </>
      ) : error ? (
        <p
          role="alert"
          className="flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground"
        >
          Market regime didn&apos;t load. {errorMessage(error)}
          <Button size="xs" variant="outline" onClick={() => void refetch()}>
            Try again
          </Button>
        </p>
      ) : (
        <p role="status" className="text-muted-foreground">
          Loading market regime
        </p>
      )}
    </section>
  );
}

function Figure({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex gap-1">
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="font-semibold">{children}</dd>
    </div>
  );
}
