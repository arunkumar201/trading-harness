import { errorMessage } from "@/api/client";
import { isActive, useCancelBacktest } from "@/api/queries";
import type { BacktestJob } from "@/api/types";
import { EmptyState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";

import { STRATEGY_INFO } from "./strategies";

export const JOB_STATES = {
  queued: "Waiting",
  running: "Running",
  done: "Done",
  failed: "Failed",
  canceled: "Cancelled",
} as const satisfies Record<BacktestJob["state"], string>;

/** A run that has no report: how far it is, or why there is none. */
export function JobView({ job }: { job: BacktestJob }) {
  const { mutate, isPending, error } = useCancelBacktest();
  const { done, total } = job.progress;
  const title = `${STRATEGY_INFO[job.strategy].title}: ${JOB_STATES[job.state].toLowerCase()}`;
  if (!isActive(job)) {
    return (
      <EmptyState title={title}>
        <p role={job.error ? "alert" : undefined}>{job.error ?? "This run has no result."}</p>
        <p>Press Run backtest to start it again.</p>
      </EmptyState>
    );
  }
  const isStopping = job.cancel_requested || isPending;
  return (
    <EmptyState
      title={title}
      action={
        <Button size="sm" variant="outline" disabled={isStopping} onClick={() => mutate(job.id)}>
          {isStopping ? "Stopping…" : "Cancel"}
        </Button>
      }
    >
      <progress
        aria-label="Sessions done"
        className="h-1.5 w-60 max-w-full accent-primary"
        value={done}
        max={total}
      />
      <p>
        {job.state === "queued"
          ? "It starts when a worker is free. You can leave this page."
          : done === total
            ? "All sessions done. Checking that the strategy used no later prices. You can leave this page."
            : `${done} of ${total} sessions done. You can leave this page.`}
      </p>
      {error !== null && (
        <p role="alert" className="text-destructive">
          {errorMessage(error)}
        </p>
      )}
    </EmptyState>
  );
}
