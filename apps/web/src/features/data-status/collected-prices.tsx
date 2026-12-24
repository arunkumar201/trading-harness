import { useQueryState } from "nuqs";
import { useId, useRef } from "react";

import { useApi } from "@/api/context";
import { useBackfills, useDailySources, useRefreshData } from "@/api/data-queries";
import { useIsOperator } from "@/api/roles";
import type { Backfill, DailySource } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { OpenIntegration } from "@/features/integrations";
import { ActionResult } from "@/features/session/action-result";
import { type AdminAction, useAdminAction } from "@/features/session/use-admin-action";
import { formatDate, formatDateTime, formatQuantity } from "@/lib/format";

import { BackfillForm } from "./backfill-form";
import { SOURCE_PARAM } from "./url-params";

const NAMES: Record<DailySource["source"], string> = {
  sample: "Sample prices",
  nse: "NSE",
  bse: "BSE",
  announcements: "Company announcements",
};
/** Announcements are collected too, and there are no past days of them to load. */
const isPrices = (source: DailySource["source"]): source is Backfill["source"] =>
  source !== "announcements";
const GAPS_SHOWN = 20;

/** The prices that the backend collects each evening: how far they go, what is missing, and loading more. */
export function CollectedPrices() {
  const api = useApi();
  const isOperator = useIsOperator();
  const id = useId();
  const { data, error, refetch } = useDailySources();
  const [open, setOpen] = useQueryState("data_source", SOURCE_PARAM);
  const refresh = useRefreshData();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement | null>(null);

  const load = (source: Backfill["source"], start: string, end: string) =>
    void action.run(() => api.startBackfill({ source, start, end })).then(refresh);
  const cancel = (backfill: Backfill) =>
    void action.run(() => api.cancelBackfill(backfill.id)).then(refresh);

  const collected =
    data?.flatMap(({ source, collecting }) => (collecting && isPrices(source) ? [source] : [])) ??
    [];
  const shown = data?.find(({ source }) => source === open);
  const retry = isOperator && shown?.collecting && isPrices(shown.source) ? shown.source : null;
  return (
    <section aria-labelledby={id} className="border-b">
      <h3 id={id} className="border-b bg-muted px-3 py-1 text-xs font-medium text-muted-foreground">
        Collected daily prices
      </h3>
      {!data &&
        (error ? (
          <ErrorState error={error} onRetry={() => void refetch()} />
        ) : (
          <LoadingState label="Loading the collected prices" rows={2} />
        ))}
      {data && (
        <div className="flex flex-col gap-2 py-1 text-xs">
          {data.length > 0 ? (
            <SourceTable
              sources={data}
              open={shown?.source ?? null}
              onOpen={(source) => void setOpen(source === open ? null : source)}
            />
          ) : (
            <p className="px-3 text-muted-foreground">No exchange&apos;s prices are collected.</p>
          )}
          {error && (
            <p role="alert" className="px-3 text-destructive">
              The last refresh failed, so this may be old.
            </p>
          )}
          {shown && (
            <Details
              source={shown}
              busy={action.busy}
              onRetry={retry ? (start, end) => load(retry, start, end) : null}
            />
          )}
          {isOperator && (
            <div className="flex flex-col gap-2 px-3 pb-1">
              {collected.length > 0 && (
                <BackfillForm
                  sources={collected.map((source) => ({ source, name: NAMES[source] }))}
                  busy={action.busy}
                  button={button}
                  onLoad={load}
                />
              )}
              <ActionResult action={action} button={button} />
              <div className="flex flex-wrap items-center gap-2 empty:hidden">
                {(["nse", "bse"] as const)
                  .filter((one) => !collected.includes(one))
                  .map((one) => (
                    <OpenIntegration key={one} id={`${one}_prices`}>
                      Collect {NAMES[one]} prices
                    </OpenIntegration>
                  ))}
              </div>
            </div>
          )}
          <Backfills action={action} onCancel={isOperator ? cancel : null} />
        </div>
      )}
    </section>
  );
}

function SourceTable({
  sources,
  open,
  onOpen,
}: {
  sources: DailySource[];
  open: DailySource["source"] | null;
  onOpen: (source: DailySource["source"]) => void;
}) {
  return (
    <table className="data-table">
      <caption className="sr-only">Sources of daily prices and how complete each one is</caption>
      <thead>
        <tr>
          <th scope="col">Source</th>
          <th scope="col">Last complete day</th>
          <th scope="col">Missing days</th>
          <th scope="col" className="hidden @lg:table-cell">
            Prices that day
          </th>
        </tr>
      </thead>
      <tbody>
        {sources.map((one) => (
          <tr key={one.source}>
            <th scope="row" className="static! font-normal whitespace-normal!">
              <button
                type="button"
                aria-expanded={open === one.source}
                className="rounded-sm font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                onClick={() => onOpen(one.source)}
              >
                {NAMES[one.source]}
              </button>{" "}
              {one.synthetic && <SampleBadge />}
              <span className="block text-muted-foreground">
                {one.collecting ? "Collected each evening" : "No longer collected"}
                {one.on_screen && ", shown in the app"}
              </span>
            </th>
            <td>
              {one.last_complete_session ? formatDate(one.last_complete_session) : "None yet"}
              {one.late && one.collecting && one.last_complete_session && (
                <span className="font-semibold"> (late)</span>
              )}
            </td>
            <td className={one.gap_count ? "font-semibold" : undefined}>
              {one.problem ? "Not known" : formatQuantity(one.gap_count)}
            </td>
            <td className="hidden @lg:table-cell">
              {formatQuantity(one.rows)}
              {one.rejected_rows > 0 && `, ${formatQuantity(one.rejected_rows)} rejected`}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const GAP_WORD = { waiting: "Not loaded yet", missing: "No file", failed: "Failed" } as const;

function Details({
  source: { source, gaps, gap_count: count, rejected, problem, updated_at: updated },
  busy,
  onRetry,
}: {
  source: DailySource;
  busy: boolean;
  onRetry: ((start: string, end: string) => void) | null;
}) {
  const first = gaps.at(-1)?.day;
  const last = gaps[0]?.day;
  return (
    <div
      role="region"
      aria-label={`Details of ${NAMES[source]}`}
      className="mx-3 flex flex-col gap-1.5 rounded-md border p-2"
    >
      {problem && <p>{problem}</p>}
      {updated && <p className="text-muted-foreground">Last change {formatDateTime(updated)}</p>}
      {gaps.length > 0 ? (
        <>
          <ul aria-label="Missing days" className="flex flex-col gap-1">
            {gaps.slice(0, GAPS_SHOWN).map(({ day, status, detail }) => (
              <li key={day} className="flex flex-wrap items-center gap-x-2">
                <span className="font-medium">{formatDate(day)}</span>
                <span className="wrap-anywhere text-muted-foreground">
                  {GAP_WORD[status]}
                  {detail && `: ${detail}`}
                </span>
                {onRetry && (
                  <Button
                    size="xs"
                    variant="outline"
                    disabled={busy}
                    aria-label={`Try ${formatDate(day)} again`}
                    onClick={() => onRetry(day, day)}
                  >
                    Try again
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {count > GAPS_SHOWN && (
            <p className="text-muted-foreground">{formatQuantity(count - GAPS_SHOWN)} more.</p>
          )}
          {onRetry && first && last && gaps.length > 1 && (
            <Button
              size="sm"
              variant="outline"
              className="self-start"
              disabled={busy}
              onClick={() => onRetry(first, last)}
            >
              Load all missing days
            </Button>
          )}
        </>
      ) : (
        !problem && <p>No day is missing.</p>
      )}
      {rejected.length > 0 && (
        <>
          <p className="font-medium">Rejected rows of the last complete day</p>
          <ul className="list-disc pl-4 text-muted-foreground">
            {rejected.slice(0, GAPS_SHOWN).map(({ line, symbol, reason }) => (
              <li key={line}>
                Line {line}
                {symbol && ` (${symbol})`}: {reason}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

const STATUS: Record<Backfill["status"], string> = {
  queued: "Waiting for the worker",
  running: "Loading",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

function Backfills({
  action,
  onCancel,
}: {
  action: AdminAction;
  onCancel: ((backfill: Backfill) => void) | null;
}) {
  const { data } = useBackfills();
  if (!data?.length) return null;
  return (
    <ul aria-label="Past days being loaded" className="flex flex-col gap-1.5 px-3 pb-1">
      {data.slice(0, 5).map((one) => {
        const { id, source, start, end, status, sessions, done, not_ok: bad, error } = one;
        const active = status === "queued" || status === "running";
        const name = `${NAMES[source]}, ${formatDate(start)} to ${formatDate(end)}`;
        return (
          <li key={id}>
            <div className="flex flex-wrap items-center gap-x-2">
              <span className="font-medium">{name}</span>
              <span className="text-muted-foreground">
                {one.stopping ? "Stopping" : STATUS[status]}
                {sessions !== null && `: ${done} of ${sessions} days`}
                {bad > 0 && `, ${bad} without a good file`}
              </span>
              {active && onCancel && (
                <Button
                  size="xs"
                  variant="outline"
                  disabled={action.busy || one.stopping}
                  aria-label={`Cancel ${name}`}
                  onClick={() => onCancel(one)}
                >
                  Cancel
                </Button>
              )}
            </div>
            {active && sessions !== null && sessions > 0 && (
              <progress
                aria-label={`Progress of ${name}`}
                value={done}
                max={sessions}
                className="h-1.5 w-full max-w-sm accent-primary"
              />
            )}
            {error && status !== "done" && (
              <p className="wrap-anywhere text-muted-foreground">{error}</p>
            )}
          </li>
        );
      })}
    </ul>
  );
}
