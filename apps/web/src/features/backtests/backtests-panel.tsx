import { useIsMutating } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { keys, useBacktest, useBacktests, useCan, useRunBacktest } from "@/api/queries";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { useIntents } from "@/workspace/preferences";

import { BacktestForm } from "./backtest-form";
import { CompareView } from "./compare-view";
import { useComparedRuns } from "./compared-runs";
import { ResultView } from "./result-view";
import { RunList } from "./run-list";

/** Not `openBacktest`: a run that ends must not pull the person back from another tab. */
const select = (backtestId: string) => {
  useIntents.setState({ backtestId });
  useComparedRuns.setState({ open: false });
};

export function BacktestsPanel() {
  const canRun = useCan("trader");
  const wanted = useIntents((state) => state.backtestId);
  const { data: runs } = useBacktests();
  const newest = runs?.[0]?.id ?? null;
  const selectedId = wanted ?? newest;
  const ticked = useComparedRuns((state) => state.ids);
  // The backend keeps a limited number of runs, so a ticked one may be gone.
  const compared = ticked.filter((id) => runs?.some((run) => run.id === id));
  const isComparing = useComparedRuns((state) => state.open) && compared.length > 1;
  const { mutate, error } = useRunBacktest();
  // Not `isPending`: that is lost when the person looks at another tab during a run.
  const isPending = useIsMutating({ mutationKey: keys.runBacktest }) > 0;
  const page = useRef<HTMLDivElement>(null);
  const result = useRef<HTMLElement>(null);

  /** The button that was pressed may be gone after this, so the focus goes to what it opened. */
  const showComparison = (open: boolean) => {
    useComparedRuns.setState({ open });
    result.current?.focus();
  };

  // On a narrow panel the result is below the form, so go to it. A wide panel has nothing to scroll.
  useEffect(() => {
    if (!(wanted || isComparing) || !page.current || !result.current) return;
    page.current.scrollTop = result.current.offsetTop;
    result.current.scrollTop = 0;
  }, [wanted, isComparing]);

  return (
    <div className="@container h-full min-h-0">
      <div
        ref={page}
        className="relative h-full overflow-y-auto @3xl:grid @3xl:grid-cols-[15rem_12rem_minmax(0,1fr)] @3xl:divide-x @3xl:overflow-hidden"
      >
        <section aria-label="Set up" className="border-b @3xl:overflow-y-auto @3xl:border-b-0">
          {canRun ? (
            <BacktestForm
              running={isPending}
              error={error}
              onRun={(spec) => mutate(spec, { onSuccess: (run) => select(run.id) })}
            />
          ) : (
            <p className="p-3 text-muted-foreground">
              Your login only reads: you can open earlier runs, but not start one. An admin can
              change that.
            </p>
          )}
        </section>
        <section
          aria-label="Runs"
          className="max-h-48 overflow-y-auto border-b @3xl:max-h-none @3xl:border-b-0"
        >
          <RunList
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
          ) : (
            <Result id={selectedId} />
          )}
        </section>
      </div>
    </div>
  );
}

function Result({ id }: { id: string | null }) {
  const canRun = useCan("trader");
  const { data, error, refetch } = useBacktest(id);
  if (!id) {
    return (
      <EmptyState title="No backtest to show">
        {canRun && "Pick a strategy and press Run backtest. "}A backtest buys and sells on past
        prices, with real costs, and compares the result with a benchmark.
      </EmptyState>
    );
  }
  if (data) return <ResultView key={data.id} run={data} />;
  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
  return <LoadingState label="Loading the backtest" />;
}
