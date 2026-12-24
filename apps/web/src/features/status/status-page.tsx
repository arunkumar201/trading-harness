import {
  CircleAlertIcon,
  CircleCheckIcon,
  CircleMinusIcon,
  CircleXIcon,
  type LucideIcon,
} from "lucide-react";

import { errorMessage } from "@/api/client";
import { useStatus } from "@/api/queries";
import type { DataFreshness, StatusData, StatusPart } from "@/api/types";
import { LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatSession, formatDateTime, formatTime, withPlainDates } from "@/lib/format";
import { cn } from "@/lib/utils";

type Look = readonly [LucideIcon, string, string];
const BAD = "text-destructive";
const QUIET = "text-muted-foreground";
const GOOD = "text-up";

const OVERALL: Record<StatusData["overall"], Look> = {
  ok: [CircleCheckIcon, GOOD, "Everything works."],
  limited: [CircleAlertIcon, QUIET, "The app works. Some parts are limited."],
  problems: [CircleXIcon, BAD, "Some parts don’t work now."],
  down: [CircleXIcon, BAD, "The app can’t save anything now."],
};
const PART: Record<StatusPart["state"], Look> = {
  ok: [CircleCheckIcon, GOOD, "Working"],
  limited: [CircleAlertIcon, "text-sample", "Limited"],
  down: [CircleXIcon, BAD, "Not working"],
  off: [CircleMinusIcon, QUIET, "Not switched on"],
};
const FRESH: Record<Exclude<DataFreshness["state"], "sample">, readonly [string, string]> = {
  ok: ["Up to date", ""],
  late: ["Late", BAD],
  none: ["None yet", QUIET],
};
const RANK: Record<StatusPart["state"], number> = { down: 0, limited: 1, ok: 2, off: 3 };

export function StatusPage() {
  const { data, error, isFetching, refetch } = useStatus();
  const again = (
    <Button size="sm" variant="outline" disabled={isFetching} onClick={() => void refetch()}>
      {isFetching ? "Checking" : "Check again"}
    </Button>
  );
  if (!data) {
    if (!error) return <LoadingState label="Checking every part" />;
    return (
      <div role="alert" className="grid gap-3 rounded-lg border bg-card p-4">
        <p className="flex items-center gap-2 font-medium">
          <CircleXIcon aria-hidden className="size-5 text-destructive" /> The app isn’t answering.
        </p>
        <p className="text-muted-foreground">{errorMessage(error)}</p>
        {again}
      </div>
    );
  }
  const [Icon, tone, words] = OVERALL[data.overall];
  const parts = data.parts.toSorted((a, b) => RANK[a.state] - RANK[b.state]);
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border bg-card p-4">
        <Icon aria-hidden className={cn("size-6 shrink-0", tone)} />
        <div className="min-w-0 flex-1 basis-52">
          <p role="status" className="text-base font-semibold">
            {words}
          </p>
          <p className="text-muted-foreground">
            Checked at {formatTime(data.checked_at, { zoneName: true })}. It looks again every half
            minute.
          </p>
          {error && (
            <p role="alert" className="text-destructive">
              This is the last answer. {errorMessage(error)}
            </p>
          )}
        </div>
        {again}
      </div>
      <section aria-label="How fresh the data is" className="rounded-lg border bg-card">
        <h2 className="border-b p-4 font-medium">How fresh the data is</h2>
        <ul className="divide-y">
          {data.data.map((item) => (
            <Fresh key={item.key} item={item} />
          ))}
        </ul>
        {data.data.length < 3 && data.overall === "down" && (
          <p className="border-t p-4 text-muted-foreground">
            The rest isn’t known until the database is back.
          </p>
        )}
      </section>
      <section aria-label="Parts of the app" className="rounded-lg border bg-card">
        <h2 className="border-b p-4 font-medium">Parts of the app</h2>
        <ul className="divide-y">
          {parts.map((part) => (
            <Part key={part.key} part={part} />
          ))}
        </ul>
      </section>
    </div>
  );
}

function Part({ part: { title, state, detail } }: { part: StatusPart }) {
  const [Icon, tone, words] = PART[state];
  return (
    <li className="grid gap-x-4 gap-y-0.5 p-4 sm:grid-cols-[13rem_9rem_1fr]">
      <h3 className="font-medium">{title}</h3>
      <p className="flex items-center gap-1.5">
        <Icon aria-hidden className={cn("size-4 shrink-0", tone)} /> {words}
      </p>
      <p className="text-muted-foreground">{withPlainDates(detail)}</p>
    </li>
  );
}

function Fresh({ item: { title, state, as_of, at, detail } }: { item: DataFreshness }) {
  return (
    <li className="grid gap-x-4 gap-y-0.5 p-4 sm:grid-cols-[13rem_9rem_1fr]">
      <h3 className="font-medium">{title}</h3>
      <p>
        {state === "sample" ? (
          <SampleBadge />
        ) : (
          <span className={FRESH[state][1]}>{FRESH[state][0]}</span>
        )}
      </p>
      <div>
        {as_of && <p>Up to {formatSession(as_of)}</p>}
        {at && !as_of && <p>Newest at {formatDateTime(at, { zoneName: true })}</p>}
        <p className="text-muted-foreground">{detail}</p>
      </div>
    </li>
  );
}
