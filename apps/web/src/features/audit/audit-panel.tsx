import { useQueryState, useQueryStates } from "nuqs";
import { useId, useMemo, type ReactNode } from "react";

import { useApi } from "@/api/context";
import { useAudit } from "@/api/queries";
import type { AuditEntry, AuditOrder } from "@/api/types";
import { ExportButton, readPages } from "@/components/export-button";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SpacerRow } from "@/components/spacer-row";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useRowWindow } from "@/components/use-row-window";
import { useDebounced } from "@/features/screener/use-debounced";
import { IST, useDisplay, zoneTitle } from "@/lib/display";
import { formatDateTime, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";

import { actionWords, actorWords, type Group, GROUPS, userWords } from "./action-words";
import { AUDIT_COLUMNS } from "./audit-csv";
import { dayOf, DETAILS_PARAM, GROUP_PARAM, LONGEST_PERSON, SEARCH_PARAMS } from "./url-params";

const ROW_HEIGHT = 48;

/** Who did what and when, in plain words, from the log that nobody can change afterwards. */
export function AuditPanel() {
  const [group, setGroup] = useQueryState("activity", GROUP_PARAM);
  const [details, setDetails] = useQueryState("activity_details", DETAILS_PARAM);
  const [search, setSearch] = useQueryStates(SEARCH_PARAMS);
  const person = useDebounced(search.activity_person.trim(), 300);
  const since = dayOf(search.activity_from);
  const until = dayOf(search.activity_to);
  const filter = useMemo(
    () => ({ person, since, until, ...(group === "all" ? {} : { kind: group }) }),
    [person, since, until, group],
  );
  const isSearch = Boolean(person || since || until || group !== "all");
  const audit = useAudit(filter);
  const api = useApi();
  const sample = api.kind === "sample";
  const entries = useMemo(() => audit.data?.pages.flatMap((page) => page.entries), [audit.data]);
  if (!entries && !isSearch) {
    if (audit.error) {
      return <ErrorState error={audit.error} onRetry={() => void audit.refetch()} />;
    }
    return <LoadingState label="Loading the activity" />;
  }
  if (!entries?.length && !isSearch && !audit.isPlaceholderData) {
    return (
      <EmptyState title="No activity yet">
        Orders, stops and sign-ins show here with who did them and when.
      </EmptyState>
    );
  }
  const shown = entries ?? [];
  const loadAll = () =>
    readPages(async (before: number | null) => {
      const page = await api.getAudit(before, filter);
      return { rows: page.entries, next: page.next };
    });
  const countWords = () => {
    if (!entries?.length) return "Nothing to show";
    // A search skips entries, so there the first and last number would say little.
    if (isSearch) return `${shown.length}${audit.hasNextPage ? " or more" : ""} found`;
    return `Entries ${entries.at(-1)?.seq} to ${entries[0]?.seq}`;
  };
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <Toolbar
        group={group}
        onGroup={(next) => void setGroup(next)}
        details={details}
        onDetails={(next) => void setDetails(next)}
        search={
          <Search
            person={search.activity_person}
            since={search.activity_from}
            until={search.activity_to}
            onPerson={(value) => void setSearch({ activity_person: value })}
            onSince={(value) => void setSearch({ activity_from: value })}
            onUntil={(value) => void setSearch({ activity_to: value })}
            onClear={() => void setSearch(null)}
          />
        }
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
          {!entries && audit.error ? (
            <ErrorState error={audit.error} onRetry={() => void audit.refetch()} />
          ) : !entries ? (
            <LoadingState label="Searching the activity" />
          ) : !(person || since || until) ? (
            <EmptyState title="Nothing of this kind yet">
              The whole log has no such entry. Choose another kind of activity.
            </EmptyState>
          ) : (
            <EmptyState title="No activity fits this search">
              Type the start of a user&apos;s name, or choose other days or another kind.
            </EmptyState>
          )}
        </div>
      )}
      <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-2 border-t px-2.5 py-1 text-xs text-muted-foreground">
        <span role={isSearch ? "status" : undefined}>{countWords()}</span>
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
  search,
  children,
}: {
  group: Group;
  onGroup: (group: Group) => void;
  details: boolean;
  onDetails: (details: boolean) => void;
  search: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  const detailsId = `${id}-details`;
  return (
    <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b px-2.5 py-1 text-xs">
      <label htmlFor={id} className="sr-only">
        Kind of activity
      </label>
      <Select
        value={group}
        onValueChange={(value) => {
          if (Object.hasOwn(GROUPS, value)) onGroup(value as Group);
        }}
      >
        <SelectTrigger id={id} size="sm" aria-label="Kind of activity" className="h-7 w-40">
          <SelectValue />
        </SelectTrigger>
        <SelectContent position="popper">
          {Object.entries(GROUPS).map(([value, words]) => (
            <SelectItem key={value} value={value}>
              {words}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {search}
      <label htmlFor={detailsId} className="flex cursor-pointer items-center gap-1.5">
        <Checkbox
          id={detailsId}
          checked={details}
          onCheckedChange={(checked) => onDetails(checked === true)}
        />
        Technical details
      </label>
      <span className="ml-auto">{children}</span>
    </div>
  );
}

/** By person and by day. The backend looks through the whole log, not only what is loaded here. */
function Search({
  person,
  since,
  until,
  onPerson,
  onSince,
  onUntil,
  onClear,
}: {
  person: string;
  since: string;
  until: string;
  onPerson: (value: string) => void;
  onSince: (value: string) => void;
  onUntil: (value: string) => void;
  onClear: () => void;
}) {
  // The log counts days in India.
  const days = useDisplay((state) => state.zone) === IST ? "" : ", IST";
  return (
    <search className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <Input
        type="text"
        aria-label="Person"
        placeholder="Person, or owner"
        title="The start of a user's name. It finds what they did and what was done to their account."
        autoComplete="off"
        spellCheck={false}
        maxLength={LONGEST_PERSON}
        value={person}
        onChange={(event) => onPerson(event.target.value)}
        className="h-7 w-32 px-2 text-xs shadow-none"
      />
      <DayField label={`From${days}`} value={since} max={until} onChange={onSince} />
      <DayField label={`To${days}`} value={until} min={since} onChange={onUntil} />
      {(person || since || until) && (
        <Button size="xs" variant="ghost" aria-label="Clear search" onClick={onClear}>
          Clear
        </Button>
      )}
    </search>
  );
}

function DayField({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string;
  value: string;
  min?: string;
  max?: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="flex items-center gap-1.5 text-muted-foreground">
      {label}
      <Input
        type="date"
        value={value}
        min={min || "2000-01-01"}
        max={max || "2099-12-31"}
        onChange={(event) => onChange(event.target.value)}
        className="h-7 w-32 px-2 text-xs text-foreground shadow-none"
      />
    </label>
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
              Time, {zoneTitle()}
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
                    <About entry={entry} />
                    <Orders orders={entry.orders} />
                    {entry.reason && (
                      <span className="block text-xs wrap-anywhere text-muted-foreground">
                        Reason: <bdi>{entry.reason}</bdi>
                      </span>
                    )}
                    <span className="block text-xs wrap-anywhere text-muted-foreground @md:hidden">
                      {actorWords(entry.actor)}, {formatDateTime(entry.at, { zoneName: true })}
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

/** Which integration was changed, or which user, when it isn't the one who made the change. */
function About({ entry }: { entry: AuditEntry }) {
  const words = entry.integration ?? userWords(entry);
  return words && <span className="block text-xs wrap-anywhere">{words}</span>;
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
