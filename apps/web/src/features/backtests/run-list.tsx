import { useId } from "react";

import { useBacktests } from "@/api/queries";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDateTime, formatPercent, toneClass } from "@/lib/format";
import { cn } from "@/lib/utils";

import { MAX_COMPARED, toggleCompared } from "./compared-runs";
import { toPercent } from "./comparison";
import { STRATEGY_INFO } from "./strategies";

interface RunListProps {
  selectedId: string | null;
  /** The ticked runs that are still in the list. */
  compared: readonly string[];
  onSelect: (id: string) => void;
  onCompare: () => void;
}

export function RunList({ selectedId, compared, onSelect, onCompare }: RunListProps) {
  const helpId = useId();
  const { data, error, refetch } = useBacktests();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading earlier backtests" rows={3} />;
  }
  if (!data.length) {
    return <p className="p-3 text-muted-foreground">Backtests you run are listed here.</p>;
  }
  const isFull = compared.length >= MAX_COMPARED;
  return (
    <>
      {data.length > 1 && (
        <div className="sticky top-0 z-10 flex flex-col gap-1 border-b bg-card px-3 py-1.5">
          <Button
            size="sm"
            variant="outline"
            disabled={compared.length < 2}
            aria-describedby={helpId}
            onClick={onCompare}
          >
            {compared.length < 2 ? "Compare" : `Compare ${compared.length} runs`}
          </Button>
          <p id={helpId} className="text-xs text-muted-foreground">
            {isFull ? `${MAX_COMPARED} is the most. Untick one to change.` : "Tick 2 to 4 runs."}
          </p>
        </div>
      )}
      <ul aria-label="Earlier backtests">
        {data.map((run) => (
          <li key={run.id} className="flex border-b">
            {data.length > 1 && (
              <label className="flex shrink-0 cursor-pointer items-start py-2 pl-3 has-disabled:cursor-not-allowed">
                <input
                  type="checkbox"
                  className="size-4 accent-primary outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  checked={compared.includes(run.id)}
                  disabled={isFull && !compared.includes(run.id)}
                  onChange={() => toggleCompared(run.id, compared)}
                />
                <span className="sr-only">
                  Compare {STRATEGY_INFO[run.strategy]?.title ?? run.strategy},{" "}
                  {formatDateTime(run.created_at)}
                </span>
              </label>
            )}
            <button
              type="button"
              aria-current={run.id === selectedId ? "true" : undefined}
              onClick={() => onSelect(run.id)}
              className={cn(
                "flex min-w-0 flex-1 flex-col gap-0.5 px-3 py-1.5 text-left hover:bg-accent",
                "focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset",
                "aria-[current]:bg-accent aria-[current]:shadow-[inset_2px_0_var(--primary)]",
              )}
            >
              <span className="flex w-full items-baseline justify-between gap-2">
                <span className="truncate font-medium">
                  {STRATEGY_INFO[run.strategy]?.title ?? run.strategy}
                </span>
                <span className={toneClass(run.metrics.net_cagr)}>
                  {formatPercent(toPercent(run.metrics.net_cagr))}
                </span>
              </span>
              <span className="flex w-full items-center justify-between gap-2 text-xs text-muted-foreground">
                {formatDateTime(run.created_at)}
                {run.synthetic && <SampleBadge label="Sample" />}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}
