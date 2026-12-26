import {
  CircleAlertIcon,
  CircleCheckIcon,
  CircleMinusIcon,
  CircleXIcon,
  RefreshCwIcon,
  type LucideIcon,
} from "lucide-react";

import { errorMessage } from "@/api/client";
import { useStatus } from "@/api/queries";
import type { DataFreshness, StatusData, StatusPart } from "@/api/types";
import { LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime, formatSession, formatTime, withPlainDates } from "@/lib/format";
import { cn } from "@/lib/utils";

type Look = readonly [LucideIcon, string, string];
const BAD = "text-destructive";
const QUIET = "text-muted-foreground";
const GOOD = "text-up";

const OVERALL: Record<StatusData["overall"], Look> = {
  ok: [CircleCheckIcon, GOOD, "Everything works."],
  limited: [CircleAlertIcon, "text-warning", "The app works. Some parts are limited."],
  problems: [CircleXIcon, BAD, "Some parts don’t work now."],
  down: [CircleXIcon, BAD, "The app can’t save anything now."],
};
const PART: Record<StatusPart["state"], Look> = {
  ok: [CircleCheckIcon, GOOD, "Working"],
  limited: [CircleAlertIcon, "text-sample", "Limited"],
  down: [CircleXIcon, BAD, "Not working"],
  off: [CircleMinusIcon, QUIET, "Not switched on"],
};
const FRESH: Record<
  Exclude<DataFreshness["state"], "sample">,
  readonly [string, "up" | "destructive" | "outline"]
> = {
  ok: ["Up to date", "up"],
  late: ["Late", "destructive"],
  none: ["None yet", "outline"],
};
const RANK: Record<StatusPart["state"], number> = { down: 0, limited: 1, ok: 2, off: 3 };

export function StatusPage() {
  const { data, error, isFetching, refetch } = useStatus();
  const again = (
    <Button size="sm" variant="outline" disabled={isFetching} onClick={() => void refetch()}>
      <RefreshCwIcon aria-hidden className={cn(isFetching && "animate-spin")} />
      {isFetching ? "Checking" : "Check again"}
    </Button>
  );
  if (!data) {
    if (!error) return <LoadingState label="Checking every part" variant="cards" />;
    return (
      <Alert variant="destructive">
        <CircleXIcon aria-hidden />
        <AlertTitle>The app isn’t answering.</AlertTitle>
        <AlertDescription className="grid gap-3">
          <span>{errorMessage(error)}</span>
          {again}
        </AlertDescription>
      </Alert>
    );
  }
  const [Icon, tone, words] = OVERALL[data.overall];
  const parts = data.parts.toSorted((a, b) => RANK[a.state] - RANK[b.state]);
  return (
    <div className="grid gap-6">
      <Card className="py-4">
        <CardContent className="flex flex-wrap items-center gap-3.5">
          <Icon aria-hidden className={cn("size-6 shrink-0", tone)} />
          <div className="min-w-0 flex-1 basis-52 space-y-0.5">
            <p role="status" className="text-base font-semibold text-foreground">
              {words}
            </p>
            <p className="text-xs text-muted-foreground tabular-nums">
              Checked at {formatTime(data.checked_at, { zoneName: true })}. It looks again every
              half minute.
            </p>
            {error && (
              <p role="alert" className="text-xs text-destructive">
                This is the last answer. {errorMessage(error)}
              </p>
            )}
          </div>
          {again}
        </CardContent>
      </Card>

      <section aria-label="How fresh the data is">
        <Card className="gap-0 overflow-hidden py-0">
          <CardHeader className="border-b border-border py-3.5">
            <CardTitle>
              <h2 className="text-base font-semibold tracking-tight">How fresh the data is</h2>
            </CardTitle>
          </CardHeader>
          <CardContent className="px-0">
            <ul className="divide-y divide-border">
              {data.data.map((item) => (
                <Fresh key={item.key} item={item} />
              ))}
            </ul>
            {data.data.length < 3 && data.overall === "down" && (
              <p className="border-t border-border px-5 py-3 text-xs text-muted-foreground">
                The rest isn’t known until the database is back.
              </p>
            )}
          </CardContent>
        </Card>
      </section>

      <section aria-label="Parts of the app">
        <Card className="gap-0 overflow-hidden py-0">
          <CardHeader className="border-b border-border py-3.5">
            <CardTitle>
              <h2 className="text-base font-semibold tracking-tight">Parts of the app</h2>
            </CardTitle>
          </CardHeader>
          <CardContent className="px-0">
            <ul className="divide-y divide-border">
              {parts.map((part) => (
                <Part key={part.key} part={part} />
              ))}
            </ul>
          </CardContent>
        </Card>
      </section>
    </div>
  );
}

function Part({ part: { title, state, detail } }: { part: StatusPart }) {
  const [Icon, tone, words] = PART[state];
  return (
    <li className="grid gap-x-4 gap-y-1 px-5 py-3.5 sm:grid-cols-[13rem_9.5rem_1fr]">
      <h3 className="font-medium text-foreground">{title}</h3>
      <p className="flex items-center gap-1.5 text-sm">
        <Icon aria-hidden className={cn("size-4 shrink-0", tone)} />
        <span>{words}</span>
      </p>
      <p className="text-sm text-muted-foreground">{withPlainDates(detail)}</p>
    </li>
  );
}

function Fresh({ item: { title, state, as_of, at, detail } }: { item: DataFreshness }) {
  return (
    <li className="grid gap-x-4 gap-y-1 px-5 py-3.5 sm:grid-cols-[13rem_9.5rem_1fr]">
      <h3 className="font-medium text-foreground">{title}</h3>
      <div>
        {state === "sample" ? (
          <SampleBadge />
        ) : (
          <Badge variant={FRESH[state][1]}>{FRESH[state][0]}</Badge>
        )}
      </div>
      <div className="space-y-0.5 text-sm tabular-nums">
        {as_of && <p className="font-medium text-foreground">Up to {formatSession(as_of)}</p>}
        {at && !as_of && (
          <p className="font-medium text-foreground">
            Newest at {formatDateTime(at, { zoneName: true })}
          </p>
        )}
        <p className="text-muted-foreground">{detail}</p>
      </div>
    </li>
  );
}
