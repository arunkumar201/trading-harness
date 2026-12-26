import { ArrowUpRightIcon, ChevronDownIcon } from "lucide-react";

import { useApi } from "@/api/context";
import { useAccountIsSample, useMarkets, useServices } from "@/api/queries";
import { hoursText, StateDot } from "@/components/market-state";
import { SampleBadge } from "@/components/sample-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { withPlainDates } from "@/lib/format";
import { navigate } from "@/lib/route";
import { FEED_WORD, HEALTH_WORD } from "@/lib/status-words";
import { cn } from "@/lib/utils";
import type { LiveState } from "@/live/feed";
import { useFeedStatus, useWatchSymbols } from "@/live/hooks";

import { usePreferences } from "./preferences";

const DOT_CLASS: Record<LiveState, string> = {
  live: "bg-up",
  connecting: "bg-warning animate-pulse",
  delayed: "bg-warning",
  offline: "bg-destructive",
  stopped: "bg-destructive",
};

/**
 * What is connected, and whether the prices on screen are live. `accountBelow`: the account strip is
 * on the screen too. Without it, `SampleStrip` says under the bar that the prices are a sample.
 */
export function StatusMenu({ accountBelow = true }: { accountBelow?: boolean }) {
  const sample = useApi().kind === "sample";
  const state = useFeedStatus((status) => status.state);
  const detail = useFeedStatus((status) => status.detail);
  const synthetic = useFeedStatus((status) => status.meta?.synthetic ?? false);
  const { data, isError } = useServices();
  // The feed only connects for a stock that somebody watches, and on a phone most screens watch none.
  useWatchSymbols([usePreferences((preferences) => preferences.symbol)]);
  const isAccountSample = useAccountIsSample();
  const broken = state === "offline" || state === "stopped";
  return (
    <>
      <span role="status" className="sr-only">
        {broken && FEED_WORD[state]}
      </span>
      <Popover>
        <PopoverTrigger asChild>
          <Button variant="ghost" size="sm" className="h-8 gap-1.5 px-2 font-normal">
            <span aria-hidden className={cn("size-2 shrink-0 rounded-full", DOT_CLASS[state])} />
            <span
              className={cn(
                "text-xs whitespace-nowrap max-sm:sr-only",
                broken && "text-destructive",
              )}
            >
              {FEED_WORD[state]}
            </span>
            <ChevronDownIcon aria-hidden className="size-3.5 text-muted-foreground max-sm:hidden" />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-80 p-0">
          <div className="flex items-start justify-between gap-2 border-b px-3 py-2.5">
            <div>
              <h2 className="text-xs font-semibold">Connected services</h2>
              <p className="mt-0.5 text-xs text-muted-foreground">
                {detail ?? "Paper trading only. Live trading is off."}
              </p>
            </div>
            <Badge variant={broken ? "down" : state === "live" ? "up" : "warning"}>
              {FEED_WORD[state]}
            </Badge>
          </div>
          <Markets />
          {isError && <p className="px-3 py-2 text-xs text-destructive">The list did not load.</p>}
          <ul className="max-h-72 divide-y overflow-y-auto">
            {data?.services.map((service) => (
              <li key={service.name} className="px-3 py-2">
                <div className="flex items-center justify-between gap-3 text-xs">
                  <span className="font-medium">{service.title}</span>
                  <span
                    className={cn(
                      "text-2xs font-medium",
                      service.health === "ok" && "text-up",
                      service.health === "degraded" && "text-warning",
                      service.health === "down" && "text-destructive",
                      service.health === "not_configured" && "text-muted-foreground",
                    )}
                  >
                    {HEALTH_WORD[service.health]}
                  </span>
                </div>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {withPlainDates(service.detail)}
                </p>
              </li>
            ))}
          </ul>
          <div className="flex items-center justify-between border-t bg-muted/30 px-3 py-1.5">
            <span className="text-2xs text-muted-foreground">
              {data?.chat.mode === "gemini" && data.chat.model
                ? `Assistant: ${data.chat.model}`
                : "Rule-based assistant"}
            </span>
            <Button
              variant="link"
              size="xs"
              className="h-auto p-0 text-xs"
              onClick={() => navigate("/status")}
            >
              System status <ArrowUpRightIcon aria-hidden />
            </Button>
          </div>
        </PopoverContent>
      </Popover>
      {/* The account strip says it while everything is a sample. A phone's bar has no room. */}
      {accountBelow && (sample || synthetic) && !isAccountSample && (
        <SampleBadge label="Sample market" className="hidden sm:inline-flex" />
      )}
    </>
  );
}

/** Each exchange and whether it is open, once the company has more than the Indian ones. */
function Markets() {
  const markets = useMarkets();
  if (!markets.length) return null;
  return (
    <ul aria-label="Markets" className="grid gap-1 border-b px-3 py-2">
      {markets.map((market) => (
        <li key={market.code} className="flex items-baseline gap-1.5 text-xs">
          <StateDot market={market} />
          <span className="font-medium">{market.code}</span>
          <span className="text-muted-foreground">{hoursText(market)}</span>
        </li>
      ))}
    </ul>
  );
}

/** Off the workspace there is no account strip, and the top bar has no room for the mark. */
export function SampleStrip() {
  const sample = useApi().kind === "sample";
  const synthetic = useFeedStatus((status) => status.meta?.synthetic ?? false);
  if (!sample && !synthetic) return null;
  return (
    // A named section is a landmark, so that a screen reader can find the mark.
    <section
      aria-label="Sample data"
      className="flex shrink-0 justify-end border-b bg-card px-3 py-0.5"
    >
      <SampleBadge label="Sample market" />
    </section>
  );
}
