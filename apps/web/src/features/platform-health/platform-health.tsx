import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { useBackups, usePlatformEvents, usePlatformHealth } from "@/api/platform-queries";
import type { PlatformBackups, PlatformEvents, PlatformOverview } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { zoneTitle } from "@/lib/display";
import { formatDateTime, formatQuantity } from "@/lib/format";

import { JobsTab } from "./jobs-tab";
import { Level } from "./level";
import { TABS, type Tab, useOnlyWaiting, useTab } from "./url-params";

const TITLES: Record<Tab, string> = {
  overview: "Overview",
  jobs: "Jobs",
  events: "Events",
  backups: "Backups",
};
const VIEWS: Record<Tab, () => ReactNode> = {
  overview: OverviewTab,
  jobs: JobsTab,
  events: EventsTab,
  backups: BackupsTab,
};

/** How the platform itself is doing. The Admin panel shows it, so only admins see it. */
export function PlatformHealth() {
  const [tab, setTab] = useTab();
  const View = VIEWS[tab];
  return (
    <section aria-label="Platform health" className="@container flex h-full min-h-0 flex-col">
      <ToggleGroup
        type="single"
        size="sm"
        aria-label="Platform health"
        value={tab}
        // Pressing the open one again gives an empty value. One is always open here.
        onValueChange={(value) => {
          const next = TABS.find((id) => id === value);
          if (next) void setTab(next);
        }}
        className="w-full shrink-0 flex-wrap justify-start border-b px-1.5 py-0.5"
      >
        {TABS.map((id) => (
          <ToggleGroupItem key={id} value={id} className="h-7 px-1.5 text-xs text-muted-foreground">
            {TITLES[id]}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <View />
      </div>
    </section>
  );
}

/** Its content once there is some. An old answer stays, with a line that says it is old. */
function Loaded<T>({
  query: { data, error, refetch },
  label,
  children,
}: {
  query: UseQueryResult<T>;
  label: string;
  children: (data: T) => ReactNode;
}) {
  if (data === undefined) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label={label} />;
  }
  return (
    <>
      {error && (
        <p role="alert" className="border-b px-3 py-1 text-xs text-destructive">
          The last refresh failed. These figures may be old.
        </p>
      )}
      {children(data)}
    </>
  );
}

const PARTS: Record<PlatformOverview["parts"][number]["name"], string> = {
  database: "Database",
  redis: "Redis",
  events: "Event delivery",
  jobs: "Background jobs",
  backups: "Backups",
};

const isTab = (name: string): name is Tab => TABS.some((id) => id === name);

function OverviewTab() {
  const [, setTab] = useTab();
  return (
    <Loaded query={usePlatformHealth()} label="Loading platform health">
      {({ parts, processes, at }) => (
        <>
          <table className="data-table">
            <caption className="sr-only">Parts of the platform</caption>
            <thead>
              <tr>
                <th scope="col">Part</th>
                <th scope="col">State</th>
                <th scope="col">Detail</th>
              </tr>
            </thead>
            <tbody>
              {parts.map(({ name, level, detail }) => (
                <tr key={name}>
                  <th scope="row" className="static! font-medium">
                    {isTab(name) ? (
                      <button
                        type="button"
                        className="rounded-sm underline underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-ring"
                        onClick={() => void setTab(name)}
                      >
                        {PARTS[name]}
                      </button>
                    ) : (
                      PARTS[name]
                    )}
                  </th>
                  <td>
                    <Level level={level} />
                  </td>
                  <td className="whitespace-normal!">{detail}</td>
                </tr>
              ))}
              {processes.map(({ process, level, instances, heard_at }) => (
                <tr key={`process ${process}`}>
                  <th scope="row" className="static! font-medium">
                    Process: {process}
                  </th>
                  <td>
                    <Level level={level} />
                  </td>
                  <td className="whitespace-normal!">
                    {level === "ok" ? `${instances} running. ` : ""}Last heard{" "}
                    {formatDateTime(heard_at, { zoneName: true })}.
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="px-3 py-2 text-xs text-muted-foreground">
            As of {formatDateTime(at, { zoneName: true })}. The market and order processes
            don&apos;t report here yet.
          </p>
        </>
      )}
    </Loaded>
  );
}

function EventsTab() {
  const [onlyWaiting, setOnlyWaiting] = useOnlyWaiting();
  return (
    <>
      <label className="flex min-h-8 items-center gap-1.5 border-b px-3 text-xs">
        <input
          type="checkbox"
          className="size-3.5 accent-primary"
          checked={onlyWaiting}
          onChange={(event) => void setOnlyWaiting(event.target.checked)}
        />
        Only events that wait
      </label>
      <Loaded query={usePlatformEvents(onlyWaiting)} label="Loading events">
        {(found) => <Events {...found} />}
      </Loaded>
    </>
  );
}

function Events({ relay, detail, lag_seconds, events }: PlatformEvents) {
  return (
    <>
      <p className="flex flex-wrap items-center gap-x-2 border-b px-3 py-1.5">
        <Level level={relay} /> {detail}
        {lag_seconds > 0 && ` The oldest waits for ${formatQuantity(Math.ceil(lag_seconds))} s.`}
      </p>
      {events.length ? (
        <table className="data-table">
          <caption className="sr-only">Newest events first</caption>
          <thead>
            <tr>
              <th scope="col">Event</th>
              <th scope="col">Saved, {zoneTitle()}</th>
              <th scope="col">Sent, {zoneTitle()}</th>
            </tr>
          </thead>
          <tbody>
            {events.map(({ seq, type, created_at, published_at }) => (
              <tr key={seq}>
                <th scope="row" className="static! font-medium">
                  {type} <span className="font-normal text-muted-foreground">{seq}</span>
                </th>
                <td>{formatDateTime(created_at)}</td>
                <td>{published_at ? formatDateTime(published_at) : "Waiting"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <EmptyState title="No events here">Events of the last week show here.</EmptyState>
      )}
    </>
  );
}

const megabytes = (bytes: number) => `${formatQuantity(Math.ceil(bytes / 1_000_000))} MB`;

function BackupsTab() {
  const query = useBackups();
  return (
    <Loaded query={query} label="Loading backups">
      {(found) => <Backups {...found} onRefresh={() => void query.refetch()} />}
    </Loaded>
  );
}

function Backups({
  level,
  detail,
  archiving,
  last_archived_at,
  last_failed_at,
  failed_count,
  runs,
  onRefresh,
}: PlatformBackups & { onRefresh: () => void }) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b px-3 py-1.5">
        <Level level={level} /> <span className="min-w-0 flex-1">{detail}</span>
        <Button size="xs" variant="outline" onClick={onRefresh}>
          Check now
        </Button>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 border-b px-3 py-2 text-xs">
        <dt className="text-muted-foreground">Changes between backups</dt>
        <dd>{archiving ? "Copied within a minute" : "Not copied"}</dd>
        <dt className="text-muted-foreground">Last copied</dt>
        <dd>
          {last_archived_at ? `${formatDateTime(last_archived_at, { zoneName: true })}` : "Never"}
        </dd>
        <dt className="text-muted-foreground">Failed copies since the start</dt>
        <dd>
          {formatQuantity(failed_count)}
          {last_failed_at && `, last on ${formatDateTime(last_failed_at, { zoneName: true })}`}
        </dd>
      </dl>
      {runs.length > 0 && (
        <table className="data-table">
          <caption className="sr-only">Finished backups, newest first</caption>
          <thead>
            <tr>
              <th scope="col">Backup</th>
              <th scope="col">Finished, {zoneTitle()}</th>
              <th scope="col" className="num">
                Size
              </th>
            </tr>
          </thead>
          <tbody>
            {runs.map(({ stamp, finished_at, size_bytes }) => (
              <tr key={stamp}>
                <th scope="row" className="static! font-medium">
                  {stamp}
                </th>
                <td>{formatDateTime(finished_at)}</td>
                <td className="num">{megabytes(size_bytes)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="px-3 py-2 text-xs text-muted-foreground">
        A backup is taken and restored on the server, with scripts/backup.sh and scripts/restore.sh.
      </p>
    </>
  );
}
