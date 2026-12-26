import { useMarkets } from "@/api/queries";
import type { MarketNow } from "@/api/types";
import { formatOpening } from "@/lib/format";
import { exchangeOf, isIndian } from "@/lib/instrument";
import { cn } from "@/lib/utils";

const DOT = {
  open: "bg-up",
  closed: "bg-muted-foreground",
  unknown: "bg-warning",
} as const satisfies Record<MarketNow["state"], string>;

/** Open, or Market closed, Thanksgiving Day */
export function stateText({ state, holiday }: MarketNow): string {
  if (state === "unknown") return "Hours not known";
  if (state === "open") return "Open";
  return holiday ? `Market closed, ${holiday}` : "Market closed";
}

/** Open until 26 Nov, 15:30 IST, or Market closed, Thanksgiving Day. Opens 27 Nov, 20:00 IST (...) */
export function hoursText(market: MarketNow): string {
  const { state, closes_at, opens_at, time_zone } = market;
  const now = stateText(market);
  if (state === "open") {
    return closes_at ? `${now} until ${formatOpening(closes_at, time_zone)}` : now;
  }
  return opens_at ? `${now}. Opens ${formatOpening(opens_at, time_zone)}` : now;
}

/** Colour is never the only sign, so words have to stand beside it. */
export function StateDot({ market }: { market: MarketNow }) {
  return <span aria-hidden className={cn("size-2 shrink-0 rounded-full", DOT[market.state])} />;
}

/**
 * Whether the exchange of a share is open. Nothing while the company has Indian markets alone. The
 * backend takes no US order on a holiday there. An Indian one waits for the next session.
 */
export function MarketNote({ symbol, className }: { symbol: string; className?: string }) {
  const market = useMarkets().find(({ code }) => code === exchangeOf(symbol));
  if (!market) return null;
  return (
    <p className={cn("flex items-baseline gap-1.5 text-2xs text-muted-foreground", className)}>
      <StateDot market={market} />
      <span>
        {market.code}: {hoursText(market)}
        {market.holiday && !isIndian(symbol) && ". No orders are taken today."}
      </span>
    </p>
  );
}
