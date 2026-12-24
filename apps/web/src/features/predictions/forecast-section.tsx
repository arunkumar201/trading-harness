import { useForecastHistory, useForecastRankings, useServices } from "@/api/queries";
import type { useForecasts } from "@/api/queries";
import type { ForecastModel, ForecastView, StockForecasts } from "@/api/types";
import {
  formatChance,
  formatReturn,
  formatShare,
  pastOfChance,
  shortRecord,
} from "@/lib/forecast-words";
import { formatDate, formatDateTime, toneClass } from "@/lib/format";
import { exchangeOf, labelOf, tickerOf } from "@/lib/instrument";

import { Calibration } from "./calibration";
import { ExperimentalSwitch, StageBadge } from "./experimental-switch";
import { History } from "./history";
import { Figure, More, QueryNote, Section } from "./parts";
import { useExperimental } from "./url-params";
import { STAGE_WORDS } from "./words";

const modelOf = (data: StockForecasts, { model_id }: ForecastView): ForecastModel | undefined =>
  data.models.find(({ id }) => id === model_id);

/** A chance never shows without the record of its model, nor for a model that isn't in use unasked. */
export const shownForecasts = (
  data: StockForecasts | undefined,
  allowExperimental: boolean,
): ForecastView[] =>
  data?.forecasts.filter((forecast) => {
    const model = modelOf(data, forecast);
    return model && (allowExperimental || model.stage === "active");
  }) ?? [];

interface Props {
  symbol: string;
  horizon: number;
  query: ReturnType<typeof useForecasts>;
  sample: boolean;
}

/** What the model expects of the stock and, right under it, how often it was right before. */
export function ForecastSection({ symbol, horizon, query, sample }: Props) {
  const [allowExperimental] = useExperimental();
  const { data } = query;
  const shown = shownForecasts(data, allowExperimental);
  const hidden = data?.forecasts.filter((forecast) => !shown.includes(forecast)) ?? [];
  return (
    <Section
      title="Model forecast"
      label={`Forecast for ${labelOf(symbol)}`}
      sample={sample}
      aside={`Next ${horizon} sessions`}
    >
      <QueryNote query={query} what="the forecast" rows={3} />
      {data && (
        <>
          {shown.map((forecast) => {
            const model = modelOf(data, forecast);
            return model && <Forecast key={forecast.id} forecast={forecast} model={model} />;
          })}
          {hidden.map((forecast) => {
            const model = modelOf(data, forecast);
            return (
              <p key={forecast.id}>
                {model
                  ? `The forecast for this stock is hidden. Its model ${model.id} is ${STAGE_WORDS[model.stage].toLowerCase()} and not approved for use.`
                  : `The forecast by ${forecast.model_id} is hidden, because the track record of that model is missing.`}
              </p>
            );
          })}
          {data.without.map(({ model_id, as_of, reason }) => (
            <p key={model_id}>
              The model gave no forecast because of this: {reason}.{" "}
              <span className="text-xs text-muted-foreground">
                Model {model_id}, prices up to {formatDate(as_of)}.
              </span>
            </p>
          ))}
          {!data.forecasts.length &&
            !data.without.length &&
            (exchangeOf(symbol) === "BSE" ? (
              <p>
                Models forecast from NSE prices only. Open {tickerOf(symbol)} NSE for the forecast
                of this company.
              </p>
            ) : (
              <NoForecast horizon={horizon} />
            ))}
          {(shown.some((forecast) => modelOf(data, forecast)?.stage !== "active") ||
            hidden.length > 0) && <ExperimentalSwitch />}
        </>
      )}
    </Section>
  );
}

function Forecast({ forecast, model }: { forecast: ForecastView; model: ForecastModel }) {
  const { probability, net_expected_return, round_trip_cost, target, loss } = forecast;
  const { track_record: record } = model;
  const past = pastOfChance(record, probability);
  return (
    <div className="flex flex-col gap-2">
      <div>
        <p className={record.enough ? "font-semibold" : "text-muted-foreground"}>
          Chance of a gain in {forecast.horizon} sessions: {formatChance(probability)}
        </p>
        <p>{shortRecord(record)}</p>
        {past && <p className="text-xs text-muted-foreground">{past}</p>}
      </div>
      <dl className="grid grid-cols-3 gap-x-3">
        <Figure
          label="Expected after costs"
          value={formatReturn(net_expected_return)}
          className={toneClass(net_expected_return)}
        />
        <Figure
          label={`Touches ${formatReturn(target)}`}
          value={formatChance(forecast.probability_target)}
        />
        <Figure
          label={`Touches ${formatReturn(-loss)}`}
          value={formatChance(forecast.probability_loss)}
        />
      </dl>
      <p className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs text-muted-foreground">
        <StageBadge stage={model.stage} />
        <span className="wrap-anywhere">
          {model.stage === "active" && "Model in use. "}Prices up to {formatDate(forecast.as_of)}.
          Made {formatDateTime(forecast.made_at)} IST. Costs of {formatShare(round_trip_cost)} are
          taken off. Model {model.id}.
        </span>
      </p>
      {forecast.late && <p className="text-xs">Made after the next open, so it is not live.</p>}
      <div>
        <More title="Track record in detail">
          <Calibration model={model} />
        </More>
        <More title="Past forecasts for this stock">
          <PastForecasts symbol={forecast.symbol} horizon={forecast.horizon} />
        </More>
      </div>
    </div>
  );
}

/** Says why there is none: no model anywhere, or just not for this stock. */
function NoForecast({ horizon }: { horizon: number }) {
  const rankings = useForecastRankings(horizon, true).data;
  const service = useServices().data?.services.find(({ name }) => name === "forecasts");
  if (rankings?.model) return <p>No forecast is saved for this stock.</p>;
  return (
    <div>
      <p>No model has saved a forecast this far ahead yet.</p>
      <p className="text-xs text-muted-foreground">
        {service && service.health !== "ok"
          ? `${service.detail} `
          : "New forecasts are made each evening. "}
        The technical reading below works without one.
      </p>
    </div>
  );
}

function PastForecasts({ symbol, horizon }: { symbol: string; horizon: number }) {
  const query = useForecastHistory(symbol, horizon);
  return (
    <>
      <QueryNote query={query} what="past forecasts" />
      {query.data && <History name={labelOf(symbol)} data={query.data} />}
    </>
  );
}
