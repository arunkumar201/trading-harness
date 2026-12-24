import { ChevronDownIcon } from "lucide-react";

import { useApi } from "@/api/context";
import { useAccountIsSample, useServices } from "@/api/queries";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useFeedStatus, useWatchSymbols } from "@/live/hooks";
import { withPlainDates } from "@/lib/format";
import { FEED_WORD, HEALTH_WORD } from "@/lib/status-words";
import { cn } from "@/lib/utils";

import { usePreferences } from "./preferences";

/** What is connected, and whether the prices on screen are live. */
export function StatusMenu() {
  const sample = useApi().kind === "sample";
  const state = useFeedStatus((status) => status.state);
  const detail = useFeedStatus((status) => status.detail);
  const synthetic = useFeedStatus((status) => status.meta?.synthetic ?? false);
  const { data, isError } = useServices();
  // The feed only connects for a stock that somebody watches, and on a phone most screens watch none.
  useWatchSymbols([usePreferences((preferences) => preferences.symbol)]);
  const saidBelow = useAccountIsSample();
  const broken = state === "offline" || state === "stopped";
  return (
    <>
      <span role="status" className="sr-only">
        {broken && FEED_WORD[state]}
      </span>
      <Popover>
        <PopoverTrigger asChild>
          <Button variant="ghost" size="sm" className="gap-1.5 px-2 font-normal">
            <span className={cn("whitespace-nowrap", broken && "text-destructive")}>
              {FEED_WORD[state]}
            </span>
            <ChevronDownIcon aria-hidden className="text-muted-foreground" />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-80 p-0">
          <div className="border-b px-3 py-2">
            <h2 className="font-medium">Connected services</h2>
            <p className="text-xs text-muted-foreground">
              {detail ?? "Paper trading only. Live trading is off."}
            </p>
          </div>
          {isError && <p className="px-3 py-2 text-destructive">The list did not load.</p>}
          <ul>
            {data?.services.map((service) => (
              <li key={service.name} className="border-b px-3 py-2 last:border-b-0">
                <p className="flex justify-between gap-3">
                  <span className="font-medium">{service.title}</span>
                  <span className={cn(service.health === "down" && "text-destructive")}>
                    {HEALTH_WORD[service.health]}
                  </span>
                </p>
                <p className="text-xs text-muted-foreground">{withPlainDates(service.detail)}</p>
              </li>
            ))}
          </ul>
        </PopoverContent>
      </Popover>
      {/* The account strip says it while everything is a sample. */}
      {(sample || synthetic) && !saidBelow && (
        <SampleBadge label="Sample market" className="hidden sm:inline-flex" />
      )}
    </>
  );
}
