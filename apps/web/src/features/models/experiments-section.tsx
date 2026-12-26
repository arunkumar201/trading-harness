import { useQueryState } from "nuqs";

import type { ExperimentRun } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { zoneTitle } from "@/lib/display";
import { formatDateTime } from "@/lib/format";

import { CompareRuns } from "./compare-runs";
import { useExperiments } from "./queries";
import {
  MODEL_PARAM,
  MODEL_VIEW_PARAM,
  MOST_COMPARED,
  RUN_SORTS,
  RUNS_PARAM,
  SORT_PARAM,
} from "./url-params";
import { FEATURES, score, share, specName, STAGES } from "./words";

const SORTS = { newest: "Newest", score: "Smallest error", return: "Highest return" } as const;

const last = Number.NEGATIVE_INFINITY;
const ORDER: Record<keyof typeof SORTS, (run: ExperimentRun) => number> = {
  newest: ({ started_at }) => Date.parse(started_at),
  score: ({ brier_score }) => (brier_score === null ? last : -brier_score),
  return: ({ net_per_period }) => net_per_period ?? last,
};

/** Every training run that MLflow has. Promoting is done under Forecast models. */
export function ExperimentsSection() {
  const { data, error, refetch } = useExperiments();
  const [sort, setSort] = useQueryState("runs_sort", SORT_PARAM);
  const [picked, setPicked] = useQueryState("runs", RUNS_PARAM);
  const [, setView] = useQueryState("models_view", MODEL_VIEW_PARAM);
  const [, setModel] = useQueryState("model", MODEL_PARAM);
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading training runs" />;
  }
  if (!data.runs.length) {
    return (
      <EmptyState title="No training run yet">
        Each training shows here within a few minutes. Models from before MLflow was on are added
        within the hour.
      </EmptyState>
    );
  }
  const runs = data.runs.toSorted((a, b) => ORDER[sort](b) - ORDER[sort](a));
  const known = picked.filter((id) => runs.some((run) => run.id === id)).slice(0, MOST_COMPARED);
  const toggle = (id: string) =>
    void setPicked(known.includes(id) ? known.filter((one) => one !== id) : [...known, id]);
  const openModel = (id: string) => {
    void setModel(id);
    void setView("models");
  };
  return (
    <div className="@container h-full overflow-y-auto">
      {(data.problem ?? error) && (
        <p role="alert" className="border-b px-3 py-1.5">
          {data.problem ?? "The newest runs couldn't be read."} These are from{" "}
          {formatDateTime(data.read_at, { zoneName: true })}.
        </p>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-3 py-1">
        <span className="text-muted-foreground">
          Pick up to {MOST_COMPARED} to compare.
          {!data.is_complete && " Only the newest runs show here."}
        </span>
        <ToggleGroup
          type="single"
          size="sm"
          aria-label="Order of the runs"
          value={sort}
          onValueChange={(value) => {
            const next = RUN_SORTS.find((id) => id === value);
            if (next) void setSort(next);
          }}
        >
          {RUN_SORTS.map((id) => (
            <ToggleGroupItem key={id} value={id} className="h-7 px-1.5 text-xs">
              {SORTS[id]}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </div>
      {known.length > 0 && <CompareRuns ids={known} onRemove={toggle} />}
      <table className="data-table">
        <caption className="sr-only">Training runs</caption>
        <thead>
          <tr>
            <th scope="col">
              <span className="sr-only">Compare</span>
            </th>
            <th scope="col">Run, {zoneTitle()}</th>
            <th scope="col" className="num">
              Return per trade, after costs
            </th>
            <th scope="col" className="num hidden @xl:table-cell">
              Error (lower is better)
            </th>
            <th scope="col" className="hidden @2xl:table-cell">
              Model
            </th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => {
            const when = formatDateTime(run.started_at);
            return (
              <tr key={run.id}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`Compare the run of ${when}`}
                    checked={known.includes(run.id)}
                    disabled={!known.includes(run.id) && known.length >= MOST_COMPARED}
                    onChange={() => toggle(run.id)}
                  />
                </td>
                <th scope="row" className="static! font-normal whitespace-normal!">
                  {when} {run.is_sample && <SampleBadge label="Made-up prices" />}
                  <span className="block text-xs text-muted-foreground">
                    {specName(run.spec)}, {FEATURES[run.features].toLowerCase()}
                    {isBest(run, runs) && `. Best of ${data.attempts[run.spec ?? ""] ?? 1} tried`}
                  </span>
                </th>
                <td className="num">{share(run.net_per_period)}</td>
                <td className="num hidden @xl:table-cell">{score(run.brier_score, 4)}</td>
                <td className="hidden @2xl:table-cell">
                  {run.model && run.stage ? (
                    <button
                      type="button"
                      className="rounded-sm underline underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      onClick={() => run.model && openModel(run.model)}
                    >
                      {STAGES[run.stage]}
                      {run.failed_checks ? `, ${run.failed_checks} checks failed` : ""}
                    </button>
                  ) : (
                    "Not in this app"
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** The best of many is often luck, so the number of tries stands beside it. */
function isBest(run: ExperimentRun, runs: readonly ExperimentRun[]): boolean {
  if (run.net_per_period === null || run.spec === null) return false;
  const same = runs.filter(
    ({ spec, is_sample }) => spec === run.spec && is_sample === run.is_sample,
  );
  return (
    same.length > 1 &&
    same.every(({ net_per_period }) => (net_per_period ?? last) <= (run.net_per_period ?? last))
  );
}
