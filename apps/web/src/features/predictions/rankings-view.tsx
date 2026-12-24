import { useForecastRankings, useServices } from "@/api/queries";
import type { ForecastModel, ForecastRankings, ForecastView, RankedForecast } from "@/api/types";
import { NotAdvice } from "@/components/not-advice";
import { SampleBadge } from "@/components/sample-badge";
import { formatChance, formatReturn, sessionsText, shortRecord } from "@/lib/forecast-words";
import { formatSession, toneClass } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { usePreferences } from "@/workspace/preferences";

import { Calibration } from "./calibration";
import { ExperimentalSwitch, StageBadge } from "./experimental-switch";
import { More, QueryNote } from "./parts";
import { useExperimental, useHorizon } from "./url-params";
import { leftOutText, reasonText } from "./words";

/** Every stock that passed the limits, strongest first, under the record of the model that ranked it. */
export function RankingsView() {
  const [horizon] = useHorizon();
  const [allowExperimental] = useExperimental();
  const query = useForecastRankings(horizon, allowExperimental);
  const { data } = query;
  return (
    <div
      // Scrolls, so the keyboard must be able to reach it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      role="region"
      aria-label="Rankings"
      className="min-h-0 flex-1 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
    >
      <div className="flex flex-col gap-x-4 gap-y-2 border-b px-2.5 py-2 @3xl:flex-row-reverse @3xl:justify-between">
        {/* With no forecast at all there is nothing to switch on. */}
        {(!data || data.model) && <ExperimentalSwitch />}
        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <QueryNote query={query} what="the rankings" rows={6} />
          {data && <About rankings={data} />}
        </div>
      </div>
      {data?.model && !data.held_back && (
        <>
          <Tables rankings={data} model={data.model} allowExperimental={allowExperimental} />
          {data.nearest.length > 0 && <Nearest forecasts={data.nearest} />}
        </>
      )}
      <NotAdvice className="px-2.5 py-2" />
    </div>
  );
}

function About({ rankings }: { rankings: ForecastRankings }) {
  const { model, held_back, considered, as_of, left_out, without_forecast, horizon } = rankings;
  const service = useServices().data?.services.find(({ name }) => name === "forecasts");
  if (!model) {
    return (
      <p>
        No model has saved a forecast this far ahead yet.{" "}
        {service && service.health !== "ok" ? service.detail : "New ones are made each evening."}
      </p>
    );
  }
  const leftOut = leftOutText(left_out);
  return (
    <>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="font-semibold">Forecast model, {sessionsText(horizon)} ahead</span>
        <StageBadge stage={model.stage} />
        {rankings.synthetic && <SampleBadge />}
      </p>
      {held_back ? (
        <p>
          No stock is ranked, because this model{" "}
          {model.stage === "retired" ? "is retired" : "has not been approved for use"}. To see its
          ranking anyway, turn on experimental models above.
        </p>
      ) : (
        <>
          <p>{shortRecord(model.track_record)}</p>
          <p className="text-xs text-muted-foreground">
            {considered} stocks checked{as_of && ` on prices up to ${formatSession(as_of)}`}.
            {leftOut && ` Left out: ${leftOut}.`}
            {without_forecast > 0 && ` ${without_forecast} without a forecast.`}
          </p>
        </>
      )}
      <More title="Track record in detail">
        <p className="pb-1 text-xs wrap-anywhere text-muted-foreground">Model {model.id}</p>
        <Calibration model={model} horizon={horizon} />
      </More>
    </>
  );
}

function Tables({
  rankings: { bullish, bearish, bearish_tested },
  model,
  allowExperimental,
}: {
  rankings: ForecastRankings;
  model: ForecastModel;
  allowExperimental: boolean;
}) {
  return (
    <div className="border-b @2xl:grid @2xl:grid-cols-2 @2xl:divide-x">
      <RankingTable title="Bullish" way="rise" stocks={bullish} model={model} />
      {bearish_tested || allowExperimental ? (
        <RankingTable title="Bearish" way="fall" stocks={bearish} model={model} />
      ) : (
        <div className="px-2.5 py-2">
          <h3 className="font-semibold">Bearish</h3>
          <p className="text-muted-foreground">
            Not shown, because the model has not passed its own test for this list.
          </p>
        </div>
      )}
    </div>
  );
}

/** What the model said about stocks that a limit removed. It keeps an empty ranking from saying nothing. */
function Nearest({ forecasts }: { forecasts: readonly ForecastView[] }) {
  const selected = usePreferences((state) => state.symbol);
  return (
    <div className="@container border-b">
      <table className="data-table">
        <caption className="px-2.5 pt-2 pb-1 text-left">
          <span className="font-semibold">Did not pass</span>{" "}
          <span className="text-xs text-muted-foreground">
            the closest {forecasts.length}, best return after costs first. Not a ranking to act on.
          </span>
        </caption>
        <thead>
          <tr>
            <th scope="col">Stock</th>
            <th scope="col" className="num">
              After costs
            </th>
            <th scope="col" className="num">
              Gain chance
            </th>
            <th scope="col" className="hidden @lg:table-cell">
              Why it did not pass
            </th>
          </tr>
        </thead>
        <tbody>
          {forecasts.map(({ id, symbol, net_expected_return, probability, left_out }) => (
            <tr key={id} className={cn("relative", symbol === selected && "bg-accent")}>
              <td className="w-full max-w-0">
                <button
                  type="button"
                  aria-current={symbol === selected || undefined}
                  title={symbol}
                  onClick={() => usePreferences.setState({ symbol })}
                  className="max-w-full truncate text-left font-semibold outline-none after:absolute after:inset-0 focus-visible:after:inset-ring-2 focus-visible:after:inset-ring-ring"
                >
                  {labelOf(symbol)}
                </button>
              </td>
              <td className={cn("num", toneClass(net_expected_return))}>
                {formatReturn(net_expected_return)}
              </td>
              <td className="num text-muted-foreground">{formatChance(probability)}</td>
              <td className="hidden whitespace-nowrap text-muted-foreground @lg:table-cell">
                {left_out && reasonText(left_out)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Shown only where there is room. The view of the stock has these as well. */
const WIDE = "num hidden @lg:table-cell";

function RankingTable({
  title,
  way,
  stocks,
  model,
}: {
  title: string;
  way: "rise" | "fall";
  stocks: readonly RankedForecast[];
  model: ForecastModel;
}) {
  const selected = usePreferences((state) => state.symbol);
  const first = stocks[0]?.forecast;
  if (!first) {
    return (
      <div className="px-2.5 py-2">
        <h3 className="font-semibold">{title}</h3>
        <p className="text-muted-foreground">
          No stock passed the limits for an expected {way}. That is a normal answer.
        </p>
      </div>
    );
  }
  return (
    <div className="@container min-w-0">
      <table className="data-table">
        <caption className="px-2.5 pt-2 pb-1 text-left">
          <span className="font-semibold">{title}</span>{" "}
          <span className="text-xs text-muted-foreground">expected to {way}</span>
        </caption>
        <thead>
          <tr>
            <th scope="col">Stock</th>
            <th scope="col" className="num">
              After costs
            </th>
            <th scope="col" className="num">
              Gain chance
            </th>
            <th scope="col" className={WIDE}>
              Touches {formatReturn(first.target)}
            </th>
            <th scope="col" className={WIDE}>
              Touches {formatReturn(-first.loss)}
            </th>
          </tr>
        </thead>
        <tbody>
          {stocks.map(({ rank, forecast }) => {
            const key = forecast.symbol;
            const isSelected = key === selected;
            const { net_expected_return } = forecast;
            return (
              <tr key={forecast.id} className={cn("relative", isSelected && "bg-accent")}>
                <td className="w-full max-w-0">
                  <span className="flex items-center gap-1.5">
                    {/* The button covers the whole row, so a click anywhere selects it. */}
                    <button
                      type="button"
                      aria-current={isSelected || undefined}
                      title={key}
                      // Not `setSymbol`, which would put the chart in front of the list on a phone.
                      onClick={() => usePreferences.setState({ symbol: key })}
                      className="min-w-0 truncate text-left font-semibold outline-none after:absolute after:inset-0 focus-visible:after:inset-ring-2 focus-visible:after:inset-ring-ring"
                    >
                      <span aria-hidden className="font-normal text-muted-foreground">
                        {rank}{" "}
                      </span>
                      {labelOf(key)}
                    </button>
                    <StageBadge stage={model.stage} />
                  </span>
                </td>
                <td className={cn("num", toneClass(net_expected_return))}>
                  {formatReturn(net_expected_return)}
                </td>
                <td className={cn("num", !model.track_record.enough && "text-muted-foreground")}>
                  {formatChance(forecast.probability)}
                </td>
                <td className={WIDE}>{formatChance(forecast.probability_target)}</td>
                <td className={WIDE}>{formatChance(forecast.probability_loss)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
