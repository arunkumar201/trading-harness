import type { ReactNode } from "react";

import { useRisk } from "@/api/queries";
import { useRefusal, useIsAdmin } from "@/api/roles";
import type { LimitUse, RiskData } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { formatPercent, formatSession } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";

import { limitAmount, limitName } from "./limit-words";

const STATE: Record<RiskData["trading_state"], string> = {
  ACTIVE: "Trading is allowed",
  REDUCING: "Only sells are allowed",
  HALTED: "Trading is stopped",
};
const CLOSE_PCT = 80;

type Used = LimitUse & { used: string; used_pct: number };
const isUsed = (limit: LimitUse): limit is Used => limit.used !== null && limit.used_pct !== null;

/** `actions` stand beside the trading state, for a screen that can change it. */
export function RiskPanel({ actions }: { actions?: ReactNode }) {
  const { data, error, isRefetchError, refetch } = useRisk();
  const isAdmin = useIsAdmin();
  const refusal = useRefusal("admin", "Changing limits");
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading risk limits" />;
  }
  const used = data.limits.filter(isUsed);
  const perOrder = data.limits.filter((limit) => !isUsed(limit));
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-3 gap-y-0.5 border-b px-3 py-1 text-xs">
        <Badge
          variant={data.trading_state === "ACTIVE" ? "up" : "destructive"}
          className="h-5 px-1.5 text-2xs font-medium"
        >
          {STATE[data.trading_state]}
        </Badge>
        <span className="font-mono text-xs">Limits version {data.limits_version}</span>
        <span className="text-muted-foreground">Prices of {formatSession(data.as_of)}</span>
        {actions && <span className="ml-auto">{actions}</span>}
        {data.trading_state_reason && <span className="w-full">{data.trading_state_reason}</span>}
        {isRefetchError && (
          <span role="alert" className="w-full text-destructive">
            Last refresh failed. These figures may be old.
          </span>
        )}
      </div>
      {data.limits.length ? (
        // Nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        <div role="region" aria-label="Risk limits" tabIndex={0} className={SCROLL_AREA}>
          <ul
            aria-label="Limits in use"
            className="grid gap-x-6 gap-y-3 px-3 py-2.5 @2xl:grid-cols-2"
          >
            {used.map((limit) => (
              <LimitBar key={limit.name} limit={limit} />
            ))}
          </ul>
          {perOrder.length > 0 && (
            <section className="border-t px-3 py-2.5">
              <h3 className="mb-1 font-medium">Checked on each order</h3>
              <dl className="grid gap-x-6 @2xl:grid-cols-2">
                {perOrder.map((limit) => (
                  <div key={limit.name} className="flex justify-between gap-3 py-0.5">
                    <dt className="text-muted-foreground">{limitName(limit)}</dt>
                    <dd className="shrink-0">{limitAmount(limit.unit, limit.limit)}</dd>
                  </div>
                ))}
              </dl>
            </section>
          )}
          <p className="border-t px-3 py-2 text-xs text-muted-foreground">
            {data.exceptions.length > 0 &&
              `These stocks have rules of their own: ${data.exceptions.map(labelOf).join(", ")}. `}
            {isAdmin
              ? "Change them under Admin."
              : (refusal ?? "Limits can't be changed in this app.")}
          </p>
        </div>
      ) : (
        <EmptyState title="No risk limits to show">
          The list came back empty. Try again in a moment.
        </EmptyState>
      )}
    </div>
  );
}

const SCROLL_AREA =
  "min-h-0 flex-1 overflow-y-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring";

function LimitBar({ limit }: { limit: Used }) {
  const { unit, used, used_pct: share } = limit;
  const name = limitName(limit);
  const amounts = `${limitAmount(unit, used)} of ${limitAmount(unit, limit.limit)}`;
  const reached = share >= 100;
  const note = reached ? "Limit reached" : share >= CLOSE_PCT ? "Close to the limit" : null;
  return (
    <li className="grid gap-1">
      <p className="flex flex-wrap justify-between gap-x-3 text-xs">
        <span className="font-medium">{name}</span>
        <span className="font-mono font-medium tabular-nums">
          {formatPercent(share, { signed: false })} used
        </span>
      </p>
      <Progress
        role="meter"
        aria-label={name}
        aria-valuenow={Math.min(100, share)}
        aria-valuetext={amounts}
        value={Math.min(100, share)}
        className="h-1.5"
        indicatorClassName={
          reached ? "bg-destructive" : share >= CLOSE_PCT ? "bg-warning" : "bg-primary"
        }
      />
      <p className="flex flex-wrap justify-between gap-x-3 text-xs text-muted-foreground">
        <span className="font-mono tabular-nums">{amounts}</span>
        {note && (
          <span className={cn("font-medium", reached ? "text-destructive" : "text-warning")}>
            {note}
          </span>
        )}
      </p>
    </li>
  );
}
