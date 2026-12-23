import { useMemo } from "react";

import { useApi } from "@/api/context";
import { useAudit } from "@/api/queries";
import type { AuditEntry } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SpacerRow } from "@/components/spacer-row";
import { Button } from "@/components/ui/button";
import { useRowWindow } from "@/components/use-row-window";
import { formatDateTime } from "@/lib/format";

import { actionWords } from "./action-words";

const ROW_HEIGHT = 48;

export function AuditPanel() {
  const audit = useAudit();
  const sample = useApi().kind === "sample";
  const entries = useMemo(() => audit.data?.pages.flatMap((page) => page.entries), [audit.data]);
  if (!entries) {
    if (audit.error) {
      return <ErrorState error={audit.error} onRetry={() => void audit.refetch()} />;
    }
    return <LoadingState label="Loading the audit log" />;
  }
  if (!entries.length) {
    return (
      <EmptyState title="Nothing in the log yet">
        Orders, stops and sign-ins show here with who did them and when.
      </EmptyState>
    );
  }
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <AuditTable entries={entries} />
      <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-2 border-t px-2.5 py-1 text-xs text-muted-foreground">
        <span>
          Entries {entries.at(-1)?.seq} to {entries[0]?.seq}
        </span>
        {sample && <SampleBadge />}
        {audit.isError && (
          <span role="alert" className="text-destructive">
            {audit.isFetchNextPageError
              ? "Older entries did not load."
              : "Last refresh failed. This list may be old."}
          </span>
        )}
        {audit.hasNextPage && (
          <Button
            size="xs"
            variant="outline"
            className="ml-auto"
            disabled={audit.isFetchingNextPage}
            onClick={() => void audit.fetchNextPage()}
          >
            {audit.isFetchingNextPage ? "Loading" : "Show older"}
          </Button>
        )}
      </div>
    </div>
  );
}

function AuditTable({ entries }: { entries: AuditEntry[] }) {
  const { scroller, indexes, before, after, measure } = useRowWindow(
    entries.length,
    ROW_HEIGHT,
    (index) => entries[index]?.seq ?? index,
  );
  return (
    <div
      ref={scroller}
      role="region"
      aria-label="Audit log"
      // Nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      className="min-h-0 flex-1 overflow-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
    >
      <table className="data-table" aria-rowcount={entries.length + 1}>
        <caption className="sr-only">What was done, newest first</caption>
        <thead>
          <tr aria-rowindex={1}>
            <th scope="col" className="hidden @lg:table-cell">
              Entry
            </th>
            <th scope="col" className="hidden @md:table-cell">
              Time
            </th>
            <th scope="col">What</th>
            <th scope="col" className="hidden @md:table-cell">
              Who
            </th>
            <th scope="col" className="num hidden @2xl:table-cell">
              Limits version
            </th>
            <th scope="col" className="hidden @3xl:table-cell">
              Trace id
            </th>
          </tr>
        </thead>
        <tbody>
          <SpacerRow height={before} />
          {indexes.map((index) => {
            const entry = entries[index];
            return (
              entry && (
                <tr key={entry.seq} ref={measure} data-index={index} aria-rowindex={index + 2}>
                  <td className="hidden @lg:table-cell">{entry.seq}</td>
                  <td className="hidden text-muted-foreground @md:table-cell">
                    <time dateTime={entry.at}>{formatDateTime(entry.at)}</time>
                  </td>
                  <td className="py-1 whitespace-normal!">
                    <span className="font-medium">{actionWords(entry.action)}</span>
                    {entry.reason && (
                      <span className="block text-xs break-words text-muted-foreground">
                        {entry.reason}
                      </span>
                    )}
                    <span className="block text-xs break-all text-muted-foreground @md:hidden">
                      {formatDateTime(entry.at)}, {entry.actor}
                    </span>
                  </td>
                  <td className="hidden @md:table-cell">{entry.actor}</td>
                  <td className="num hidden @2xl:table-cell">{entry.limits_version ?? "–"}</td>
                  <td className="hidden max-w-48 truncate text-muted-foreground @3xl:table-cell">
                    {entry.trace_id ?? "–"}
                  </td>
                </tr>
              )
            );
          })}
          <SpacerRow height={after} />
        </tbody>
      </table>
    </div>
  );
}
