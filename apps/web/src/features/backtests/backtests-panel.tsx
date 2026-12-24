import { useMutationState } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { ApiError } from "@/api/client";
import {
  isActive,
  keys,
  useBacktest,
  useBacktestJobs,
  useBacktests,
  useRunBacktest,
} from "@/api/queries";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { RunRefused } from "@/components/run-refused";
import { useIntents } from "@/workspace/preferences";

import { BacktestForm } from "./backtest-form";
import { CompareView } from "./compare-view";
import { useComparedRuns } from "./compared-runs";
import { JobView } from "./job-view";
import { ResultView } from "./result-view";
import { RunList } from "./run-list";

/** Not `openBacktest`: a run that ends must not pull the person back from another tab. */
const select = (backtestId: string) => {
  useIntents.setState({ backtestId });
  useComparedRuns.setState({ open: false });
};

export function BacktestsPanel() {
  const wanted = useIntents((state) => state.backtestId);
  const { data: runs } = useBacktests();
  const newest = runs?.[0]?.id ?? null;
  const jobs = useBacktestJobs();
  // A run that has no report yet isn't gone, so don't ask for it: the "not found" would stay in the cache.
  const hasReport = jobs.isFetched && !jobs.data?.some(({ id }) => id === wanted);
  const { data: asked, error } = useBacktest(hasReport ? wanted : null);
  const refusal = !asked && error instanceof ApiError && error.status === 404 ? error : null;
  // After a reload nothing is picked, so show the run that is still going.
  const selectedId = refusal ? newest : (wanted ?? jobs.data?.find(isActive)?.id ?? newest);
  const job = jobs.data?.find(({ id }) => id === selectedId);
  const ticked = useComparedRuns((state) => state.ids);
  // The backend keeps a limited number of runs, so a ticked one may be gone.
  const compared = ticked.filter((id) => runs?.some((run) => run.id === id));
  const isComparing = useComparedRuns((state) => state.open) && compared.length > 1;
  const { mutateAsync } = useRunBacktest();
  // Not from `useRunBacktest`: that forgets a run when the person looks at another tab.
  const lastRun = useMutationState({ filters: { mutationKey: keys.runBacktest } }).at(-1);
  const isPending = lastRun?.status === "pending";
  const page = useRef<HTMLDivElement>(null);
  const result = useRef<HTMLElement>(null);

  /** The button that was pressed may be gone after this, so the focus goes to what it opened. */
  const showComparison = (open: boolean) => {
    useComparedRuns.setState({ open });
    result.current?.focus();
  };

  const hasResult = asked !== undefined;
  // On a narrow panel the result is below the form, so go to it, and again once its report is there. A wide panel has nothing to scroll.
  useEffect(() => {
    if (!(wanted || isComparing) || !page.current || !result.current) return;
    page.current.scrollTop = result.current.offsetTop;
    result.current.scrollTop = 0;
    // oxlint-disable-next-line react/exhaustive-effect-dependencies -- a report that comes scrolls again
  }, [wanted, isComparing, hasResult]);

  return (
    <div className="@container h-full min-h-0">
      <div
        ref={page}
        className="relative h-full overflow-y-auto @3xl:grid @3xl:grid-cols-[15rem_12rem_minmax(0,1fr)] @3xl:divide-x @3xl:overflow-hidden"
      >
        <section aria-label="Set up" className="border-b @3xl:overflow-y-auto @3xl:border-b-0">
          <BacktestForm
            running={isPending}
            error={lastRun?.error ?? null}
            // A promise, because `mutate` drops its callbacks when this panel closes during the run.
            onRun={(spec) =>
              void mutateAsync(spec).then(
                ({ id }) => select(id),
                () => {}, // shown above the button
              )
            }
          />
        </section>
        <section
          aria-label="Runs"
          className="max-h-48 overflow-y-auto border-b @3xl:max-h-none @3xl:border-b-0"
        >
          <RunList
            jobs={jobs.data ?? []}
            selectedId={isComparing ? null : selectedId}
            compared={compared}
            onSelect={select}
            onCompare={() => showComparison(true)}
          />
        </section>
        <section
          ref={result}
          aria-label="Result"
          // Scrolls, so the keyboard must be able to reach it.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          className="@container min-w-0 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset @3xl:overflow-y-auto"
        >
          <p role="status" className="sr-only">
            {isPending ? "Running the backtest" : ""}
          </p>
          {isComparing ? (
            <CompareView ids={compared} onClose={() => showComparison(false)} />
          ) : !jobs.isFetched ? (
            <LoadingState label="Loading the backtest" />
          ) : job ? (
            <JobView key={job.id} job={job} />
          ) : (
            <>
              {refusal && <RunRefused error={refusal} hasNewest={newest !== null} />}
              <Result id={selectedId} />
            </>
          )}
        </section>
      </div>
    </div>
  );
}

function Result({ id }: { id: string | null }) {
  const { data, error, refetch } = useBacktest(id);
  if (!id) {
    return (
      <EmptyState title="No backtest to show">
        Pick a strategy and press Run backtest. It buys and sells on past prices, with real costs,
        and compares the result with a benchmark.
      </EmptyState>
    );
  }
  if (data) return <ResultView key={data.id} run={data} />;
  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
  return <LoadingState label="Loading the backtest" />;
}
