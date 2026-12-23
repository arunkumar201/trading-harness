import { useForecastScores, usePredictionModels } from "@/api/tool-queries";
import type { ForecastScores } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { toneClass } from "@/lib/format";

import { Figure } from "./figure";
import { checkName, formatReturn, formatShare } from "./words";

/** Which release checks the model behind the ranking passed. */
export function ModelChecks({ horizon, modelId }: { horizon: number; modelId: string }) {
  const { data, error, refetch } = usePredictionModels(horizon);
  const model = data?.data.models.find(({ model_id }) => model_id === modelId);
  return (
    <section aria-label="Model checks" className="border-b px-2.5 py-2">
      <h3 className="font-medium">Model checks</h3>
      {model ? (
        <>
          <p>
            Passed {model.checks_passed} of {model.checks_total} release checks.
          </p>
          {model.failed_checks.length > 0 && (
            <details className="text-xs text-muted-foreground">
              <summary>Checks that it did not pass</summary>
              <ul className="list-disc pl-4">
                {model.failed_checks.map((name) => (
                  <li key={name}>{checkName(name)}</li>
                ))}
              </ul>
            </details>
          )}
        </>
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : data ? (
        <p className="text-muted-foreground">The checks of this model are not saved.</p>
      ) : (
        <LoadingState label="Loading the model checks" rows={1} />
      )}
    </section>
  );
}

/** How earlier forecasts compared with what happened, also those that the ranking left out. */
export function TrackRecord({ horizon, isSample }: { horizon: number; isSample: boolean }) {
  const { data, error, refetch } = useForecastScores(horizon, isSample);
  return (
    <section aria-label="Track record" className="border-b px-2.5 py-2">
      <h3 className="font-medium">
        Track record over {horizon} sessions{isSample && ", on sample prices"}
      </h3>
      {data ? (
        <Scores scores={data.data.scorecard.overall} />
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading the track record" rows={2} />
      )}
    </section>
  );
}

function Scores({ scores }: { scores: ForecastScores }) {
  const { total, n, pending, late, unresolved, hit_rate, hit_rate_ci95: range } = scores;
  if (!total) {
    return (
      <p className="text-muted-foreground">
        No forecast is on record yet. Only those made before the next open are kept, so that the
        result can't be known.
      </p>
    );
  }
  const others = [
    pending && `${pending} waiting for their result`,
    late && `${late} saved too late to count`,
    unresolved && `${unresolved} without a result`,
  ].filter((part) => !!part);
  return (
    <>
      <p className="text-xs text-muted-foreground">
        {total} forecasts on record, {n} with a result
        {others.length > 0 && `, ${others.join(", ")}`}. The ones that the ranking left out count
        too.
      </p>
      {hit_rate !== null && (
        <>
          <dl className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-1.5 @lg:grid-cols-4">
            <Figure
              label={
                range
                  ? `Right direction (likely ${formatShare(range.low)} to ${formatShare(range.high)})`
                  : "Right direction"
              }
              value={formatShare(hit_rate)}
            />
            <Figure label="How often the price rose" value={share(scores.base_rate)} />
            <Figure
              label="Average result after costs"
              value={scores.mean_net_return === null ? "–" : formatReturn(scores.mean_net_return)}
              tone={toneClass(scores.mean_net_return ?? 0)}
            />
            <Figure
              label="Brier score (0 is perfect)"
              value={scores.brier_score === null ? "–" : scores.brier_score.toFixed(3)}
            />
          </dl>
          {scores.warnings.map((warning) => (
            <p key={warning} className="mt-1 text-xs text-muted-foreground">
              {warning}
            </p>
          ))}
        </>
      )}
    </>
  );
}

const share = (value: number | null): string => (value === null ? "–" : formatShare(value));
