import type { ReactNode } from "react";

import type { useForecasts } from "@/api/queries";
import type { ForecastModel, ForecastView } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { recordText, formatReturn, formatShare } from "@/lib/forecast-words";
import { formatDate, formatDateTime, formatQuantity, toneClass } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";

import { RetiredBadge } from "./model-marks";

interface Props {
  symbol: string;
  horizon: number;
  query: ReturnType<typeof useForecasts>;
}

/** What the model expects of the selected stock, and how often it was right before. */
export function ForecastSection({ symbol, horizon, query }: Props) {
  const { data, error, refetch } = query;
  const name = labelOf(symbol);
  return (
    <section aria-label={`Forecast for ${name}`} className="border-b px-2.5 py-2">
      <h3 className="font-medium">
        {name} over {horizon} sessions
      </h3>
      {data ? (
        <>
          {data.forecasts.map((forecast) => (
            <Figures
              key={forecast.id}
              forecast={forecast}
              model={data.models.find(({ id }) => id === forecast.model_id)}
            />
          ))}
          {data.without.map((refused) => (
            <p key={refused.model_id} className="text-muted-foreground">
              Model {refused.model_id} gave no forecast on {formatDate(refused.as_of)}, because of
              this: {refused.reason}.
            </p>
          ))}
          {!data.forecasts.length && !data.without.length && (
            <p className="text-muted-foreground">No forecast is saved for this stock.</p>
          )}
        </>
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading the forecast" rows={3} />
      )}
    </section>
  );
}

function Figures({
  forecast,
  model,
}: {
  forecast: ForecastView;
  model: ForecastModel | undefined;
}) {
  const { expected_return, net_expected_return, round_trip_cost, target, loss } = forecast;
  return (
    <>
      <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
        <span>
          Made {formatDateTime(forecast.made_at)} by {forecast.model_id}, from prices up to{" "}
          {formatDate(forecast.as_of)}.
          {forecast.late && " Made after the next open, so this is not a live forecast."}
        </span>
        {forecast.model_retired && <RetiredBadge />}
      </p>
      <dl className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-1.5 @lg:grid-cols-5">
        <Figure label="Chance of a gain" value={formatShare(forecast.probability)} />
        <Figure
          label="Expected return before costs"
          value={formatReturn(expected_return)}
          tone={toneClass(expected_return)}
        />
        <Figure
          label={`After costs of ${formatShare(round_trip_cost)}`}
          value={formatReturn(net_expected_return)}
          tone={toneClass(net_expected_return)}
        />
        <Figure
          label={`Chance of touching ${formatReturn(target)} on the way`}
          value={formatShare(forecast.probability_target)}
        />
        <Figure
          label={`Chance of touching ${formatReturn(-loss)} on the way`}
          value={formatShare(forecast.probability_loss)}
        />
      </dl>
      {model && <PastOfChance model={model} probability={forecast.probability} />}
    </>
  );
}

function PastOfChance({ model, probability }: { model: ForecastModel; probability: number }) {
  const { calibration, enough } = model.track_record;
  // The last group holds a chance of exactly 1 as well.
  const group = calibration.find(
    ({ low, high }) => probability >= low && (probability < high || high === 1),
  );
  return (
    <p className="mt-2">
      {recordText(model.track_record)}
      {enough &&
        group &&
        ` When it said ${range(group.low, group.high)}, a gain followed ${formatShare(group.gain_share)} of ${formatQuantity(group.forecasts)} times.`}
    </p>
  );
}

/** 0.6 to 0.7 is "60 to 70%" */
export const range = (low: number, high: number): string =>
  `${Math.round(low * 100)} to ${Math.round(high * 100)}%`;

function Figure({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <div className="flex flex-col justify-between gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className={cn("font-semibold", tone)}>{value}</dd>
    </div>
  );
}
