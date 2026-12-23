import type { ReactNode } from "react";

import type { useStockForecast } from "@/api/tool-queries";
import type { StockForecast } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { formatDate, toneClass } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";

import { formatReturn, formatShare } from "./words";

interface Props {
  symbol: string;
  horizon: number;
  query: ReturnType<typeof useStockForecast>;
}

/** What the model expects of the selected stock. */
export function ForecastSection({ symbol, horizon, query }: Props) {
  const { data, error, refetch } = query;
  return (
    <section aria-label={`Forecast for ${labelOf(symbol)}`} className="border-b px-2.5 py-2">
      <h3 className="font-medium">
        {labelOf(symbol)} over {horizon} sessions
      </h3>
      {data ? (
        data.data.forecasts.length ? (
          data.data.forecasts.map((forecast) => (
            <Figures key={forecast.forecast_id} forecast={forecast} />
          ))
        ) : (
          <p className="text-muted-foreground">No forecast is saved for this stock.</p>
        )
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading the forecast" rows={3} />
      )}
    </section>
  );
}

function Figures({ forecast }: { forecast: StockForecast }) {
  const { spec, expected_return, net_expected_return, round_trip_cost } = forecast;
  return (
    <>
      <p className="text-xs text-muted-foreground">
        From prices up to {formatDate(forecast.as_of_session)}.
        {forecast.is_backfill && " Made after the fact, so this is not a live forecast."}
      </p>
      <dl className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-1.5 @lg:grid-cols-5">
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
        <Figure label="Chance of a gain" value={formatShare(forecast.prob_positive)} />
        <Figure
          label={`Chance of touching ${formatReturn(spec.target)} on the way`}
          value={formatShare(forecast.prob_target)}
        />
        <Figure
          label={`Chance of touching ${formatReturn(-spec.loss)} on the way`}
          value={formatShare(forecast.prob_loss)}
        />
      </dl>
    </>
  );
}

function Figure({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <div className="flex flex-col justify-between gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className={cn("font-semibold", tone)}>{value}</dd>
    </div>
  );
}
