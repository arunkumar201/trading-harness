import { useQueryState } from "nuqs";
import { useId, useMemo, type ReactNode } from "react";

import { useApi } from "@/api/context";
import { useAudit } from "@/api/queries";
import type { AuditEntry, AuditOrder } from "@/api/types";
import { ExportButton, readPages } from "@/components/export-button";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SpacerRow } from "@/components/spacer-row";
import { Button } from "@/components/ui/button";
import { useRowWindow } from "@/components/use-row-window";
import { formatDateTime, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";

import { actionWords, actorWords, type Group, GROUPS, isInGroup } from "./action-words";
import { AUDIT_COLUMNS } from "./audit-csv";
import { DETAILS_PARAM, GROUP_PARAM } from "./url-params";

const ROW_HEIGHT = 48;

/** Who did what and when, in plain words, from the log that nobody can change afterwards. */
export function AuditPanel() {
  const [group, setGroup] = useQueryState("activity", GROUP_PARAM);
  const [details, setDetails] = useQueryState("activity_details", DETAILS_PARAM);
  const audit = useAudit();
  const api = useApi();
  const sample = api.kind === "sample";
  const entries = useMemo(() => audit.data?.pages.flatMap((page) => page.entries), [audit.data]);
  if (!entries) {
    if (audit.error) {
      return <ErrorState error={audit.error} onRetry={() => void audit.refetch()} />;
    }
    return <LoadingState label="Loading the activity" />;
  }
  if (!entries.length) {
    return (
      <EmptyState title="No activity yet">
        Orders, stops and sign-ins show here with who did them and when.
      </EmptyState>
    );
  }
  const shown = entries.filter(({ action }) => isInGroup(action, group));
  const loadAll = async () => {
    const { rows, isWhole } = await readPages(async (before: number | null) => {
      const page = await api.getAudit(before);
      return { rows: page.entries, next: page.next };
    });
    return { rows: rows.filter(({ action }) => isInGroup(action, group)), isWhole };
  };
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <Toolbar
        group={group}
        onGroup={(next) => void setGroup(next)}
        details={details}
        onDetails={(next) => void setDetails(next)}
      >
        <ExportButton
          what="activity entries"
          fileName="activity"
          columns={AUDIT_COLUMNS}
          load={loadAll}
        />
      </Toolbar>
      {shown.length ? (
        <AuditTable entries={shown} details={details} />
      ) : (
        <div className="min-h-0 flex-1">
          <EmptyState title="Nothing of this kind in the entries loaded so far">
            {audit.hasNextPage ? "Older entries may have some." : "The log has no older entries."}
          </EmptyState>
        </div>
      )}
      <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-2 border-t px-2.5 py-1 text-xs text-muted-foreground">
        <span>
          {group !== "all" && `${shown.length} shown from `}
          {group === "all" ? "Entries" : "entries"} {entries.at(-1)?.seq} to {entries[0]?.seq}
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

function Toolbar({
  group,
  onGroup,
  details,
  onDetails,
  children,
}: {
  group: Group;
  onGroup: (group: Group) => void;
  details: boolean;
  onDetails: (details: boolean) => void;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-4 gap-y-1 border-b px-2.5 py-1 text-xs">
      <label htmlFor={id} className="sr-only">
        Kind of activity
      </label>
      <select
        id={id}
        value={group}
        className="h-7 rounded-md border border-input bg-card px-2 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50"
        onChange={(event) => {
          const { value } = event.target;
          if (Object.hasOwn(GROUPS, value)) onGroup(value as Group);
        }}
      >
        {Object.entries(GROUPS).map(([value, words]) => (
          <option key={value} value={value}>
            {words}
          </option>
        ))}
      </select>
      <label className="flex items-center gap-1.5">
        <input
          type="checkbox"
          checked={details}
          className="size-3.5 accent-primary"
          onChange={(event) => onDetails(event.target.checked)}
        />
        Technical details
      </label>
      <span className="ml-auto">{children}</span>
    </div>
  );
}

function AuditTable({ entries, details }: { entries: AuditEntry[]; details: boolean }) {
  const { scroller, indexes, before, after, measure } = useRowWindow(
    entries.length,
    ROW_HEIGHT,
    (index) => entries[index]?.seq ?? index,
  );
  return (
    <div
      ref={scroller}
      role="region"
      aria-label="Activity log"
      // Nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      className="min-h-0 flex-1 overflow-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
    >
      <table className="data-table" aria-rowcount={entries.length + 1}>
        <caption className="sr-only">What was done, newest first</caption>
        <thead>
          <tr aria-rowindex={1}>
            <th scope="col" className="hidden w-px @md:table-cell">
              Time, IST
            </th>
            <th scope="col" className="hidden w-px @md:table-cell">
              Who
            </th>
            <th scope="col">What</th>
            {details && (
              <>
                <th scope="col" className="hidden @lg:table-cell">
                  In the log
                </th>
                <th scope="col" className="num hidden @2xl:table-cell">
                  Limits version
                </th>
                <th scope="col" className="hidden @3xl:table-cell">
                  Trace id
                </th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          <SpacerRow height={before} />
          {indexes.map((index) => {
            const entry = entries[index];
            return (
              entry && (
                <tr key={entry.seq} ref={measure} data-index={index} aria-rowindex={index + 2}>
                  <td className="hidden text-muted-foreground @md:table-cell">
                    <time dateTime={entry.at}>{formatDateTime(entry.at)}</time>
                  </td>
                  <td className="hidden max-w-56 truncate @md:table-cell">
                    {actorWords(entry.actor)}
                  </td>
                  <td className="py-1 whitespace-normal!">
                    <span className="font-medium">{actionWords(entry.action)}</span>
                    <Orders orders={entry.orders} />
                    {entry.reason && (
                      <span className="block text-xs wrap-anywhere text-muted-foreground">
                        Reason: <bdi>{entry.reason}</bdi>
                      </span>
                    )}
                    <span className="block text-xs wrap-anywhere text-muted-foreground @md:hidden">
                      {actorWords(entry.actor)}, {formatDateTime(entry.at)} IST
                    </span>
                    {details && (
                      <span className="block text-xs break-all text-muted-foreground @lg:hidden">
                        {logWords(entry)}
                      </span>
                    )}
                  </td>
                  {details && (
                    <>
                      <td className="hidden text-muted-foreground @lg:table-cell">
                        {logWords(entry)}
                      </td>
                      <td className="num hidden @2xl:table-cell">{entry.limits_version ?? "–"}</td>
                      <td className="hidden max-w-48 truncate text-muted-foreground @3xl:table-cell">
                        {entry.trace_id ?? "–"}
                      </td>
                    </>
                  )}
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

const MOST_ORDERS = 3;

/** Which stock and order it is about: "Buy 10 ZELQORA NSE". */
function Orders({ orders }: { orders: readonly AuditOrder[] }) {
  if (!orders.length) return null;
  const words = orders
    .slice(0, MOST_ORDERS)
    .map(
      ({ side, quantity, symbol }) =>
        `${side === "BUY" ? "Buy" : "Sell"} ${formatQuantity(quantity)} ${labelOf(symbol)}`,
    );
  const more = orders.length - words.length;
  return (
    <span className="block text-xs wrap-anywhere">
      {words.join(", ")}
      {more > 0 && `, and ${more} more`}
    </span>
  );
}

const logWords = ({ seq, action, actor, orders }: AuditEntry): string =>
  [`${seq}`, action, actor, ...orders.flatMap(({ id }) => (id ? [`order ${id}`] : []))].join(", ");
