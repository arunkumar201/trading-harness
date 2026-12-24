import { useQueryStates } from "nuqs";

import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { FactorForm } from "./factor-form";
import { useFactorRuns, useFactors } from "./queries";
import { ResultView, STATE_WORDS } from "./result-view";
import { PARAMS } from "./url-params";

/** Tests whether a factor ranked stocks by what came next: the form, the past tests and one result. */
export default function FactorLab() {
  const [{ vibe_factors_run: asked }, setParams] = useQueryStates(PARAMS);
  const choices = useFactors();
  const list = useFactorRuns();
  if (!choices.data || !list.data) {
    const error = choices.error ?? list.error;
    const retry = () => void Promise.all([choices.refetch(), list.refetch()]);
    if (error) return <ErrorState error={error} onRetry={retry} />;
    return <LoadingState label="Loading the factor lab" />;
  }
  const { runs, tried } = list.data;
  const shown = asked ?? runs[0]?.id ?? null;
  const open = (id: string) => void setParams({ vibe_factors_run: id });
  return (
    <div className="@container h-full min-h-0">
      <div className="h-full overflow-y-auto @3xl:grid @3xl:grid-cols-[17rem_minmax(0,1fr)] @3xl:divide-x @3xl:overflow-hidden">
        <div className="border-b @3xl:overflow-y-auto @3xl:border-b-0">
          <FactorForm choices={choices.data} onStarted={open} />
          {runs.length > 0 && (
            <ul aria-label="Your tests" className="max-h-48 overflow-y-auto @3xl:max-h-none">
              {runs.map((run) => (
                <li key={run.id} className="border-b">
                  <button
                    type="button"
                    aria-current={run.id === shown ? "true" : undefined}
                    onClick={() => open(run.id)}
                    className={cn(
                      "flex w-full flex-col px-3 py-1.5 text-left outline-none hover:bg-accent",
                      "focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
                      "aria-[current]:bg-accent",
                    )}
                  >
                    <span className="flex justify-between gap-2">
                      <span className="font-medium">
                        {run.factor}, {run.horizon} sessions
                      </span>
                      <span className={cn(run.state === "failed" && "text-destructive")}>
                        {STATE_WORDS[run.state]}
                      </span>
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {run.sector ?? "All stocks"}, {formatDateTime(run.created_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <section
          aria-label="Result"
          // Scrolls, so the keyboard must be able to reach it.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          className="min-w-0 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset @3xl:overflow-y-auto"
        >
          {shown ? (
            <ResultView key={shown} id={shown} tried={tried} />
          ) : (
            <EmptyState title="No factor tested yet">
              A factor is a number worked out from past prices and volume. A test asks whether
              stocks with a high number did better afterwards than those with a low one. Try roc20:
              how far the price moved in 20 sessions.
            </EmptyState>
          )}
        </section>
      </div>
    </div>
  );
}
