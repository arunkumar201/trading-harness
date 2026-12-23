import { ChevronDownIcon } from "lucide-react";

import { useApi } from "@/api/context";
import { useServices } from "@/api/queries";
import type { Health } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { LiveState } from "@/live/feed";
import { useFeedStatus } from "@/live/hooks";
import { cn } from "@/lib/utils";

const FEED: Record<LiveState, string> = {
  connecting: "Connecting",
  live: "Prices live",
  delayed: "Prices delayed",
  offline: "Prices offline",
  stopped: "Prices stopped",
};

const HEALTH: Record<Health, string> = {
  ok: "Working",
  degraded: "Partly working",
  down: "Not answering",
  not_configured: "Not connected",
};

/** What is connected, and whether the prices on screen are live. */
export function StatusMenu() {
  const sample = useApi().kind === "sample";
  const state = useFeedStatus((status) => status.state);
  const detail = useFeedStatus((status) => status.detail);
  const synthetic = useFeedStatus((status) => status.meta?.synthetic ?? false);
  const { data, isError } = useServices();
  const broken = state === "offline" || state === "stopped";
  return (
    <>
      <span role="status" className="sr-only">
        {broken && FEED[state]}
      </span>
      <Popover>
        <PopoverTrigger asChild>
          <Button variant="ghost" size="sm" className="gap-1.5 px-2 font-normal">
            <span className={cn("whitespace-nowrap", broken && "text-destructive")}>
              {FEED[state]}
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
                    {HEALTH[service.health]}
                  </span>
                </p>
                <p className="text-xs text-muted-foreground">{service.detail}</p>
              </li>
            ))}
          </ul>
        </PopoverContent>
      </Popover>
      {(sample || synthetic) && (
        <SampleBadge label="Sample market" className="hidden sm:inline-flex" />
      )}
    </>
  );
}
