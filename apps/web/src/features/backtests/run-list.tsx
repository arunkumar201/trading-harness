import { useId } from "react";

import { isActive, useBacktests } from "@/api/queries";
import type { BacktestJob } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDateTime, formatPercent, toneClass } from "@/lib/format";
import { cn } from "@/lib/utils";

import { MAX_COMPARED, toggleCompared } from "./compared-runs";
import { toPercent } from "./comparison";
import { JOB_STATES } from "./job-view";
import { engineWords, STRATEGY_INFO } from "./strategies";

const rowClass = cn(
  "flex min-w-0 flex-1 flex-col gap-0.5 px-3 py-1.5 text-left hover:bg-accent",
  "focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset",
  "aria-[current]:bg-accent aria-[current]:shadow-[inset_2px_0_var(--primary)]",
);

interface RunListProps {
  /** Runs without a report. */
  jobs: readonly BacktestJob[];
  selectedId: string | null;
  /** The ticked runs that are still in the list. */
  compared: readonly string[];
  onSelect: (id: string) => void;
  onCompare: () => void;
}

export function RunList({ jobs, selectedId, compared, onSelect, onCompare }: RunListProps) {
  const helpId = useId();
  const { data, error, refetch } = useBacktests();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading earlier backtests" rows={3} />;
  }
  if (!data.length) {
    return (
      <>
        <JobList jobs={jobs} selectedId={selectedId} onSelect={onSelect} />
        <p className="p-3 text-muted-foreground">Backtests that are done are listed here.</p>
      </>
    );
  }
  const isFull = compared.length >= MAX_COMPARED;
  return (
    <>
      <JobList jobs={jobs} selectedId={selectedId} onSelect={onSelect} />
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
              className={rowClass}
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
              <span className="text-xs text-muted-foreground">{engineWords(run.engine)}</span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

/** Runs without a report, above the finished ones. */
function JobList({ jobs, selectedId, onSelect }: Omit<RunListProps, "compared" | "onCompare">) {
  if (!jobs.length) return null;
  return (
    <ul aria-label="Backtests without a result">
      {jobs.map((job) => (
        <li key={job.id} className="flex border-b">
          <button
            type="button"
            aria-current={job.id === selectedId ? "true" : undefined}
            onClick={() => onSelect(job.id)}
            className={rowClass}
          >
            <span className="flex w-full items-baseline justify-between gap-2">
              <span className="truncate font-medium">{STRATEGY_INFO[job.strategy].title}</span>
              <span className="text-muted-foreground">{JOB_STATES[job.state]}</span>
            </span>
            <span className="text-xs text-muted-foreground">
              {isActive(job)
                ? `${job.progress.done} of ${job.progress.total} sessions`
                : formatDateTime(job.created_at)}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
