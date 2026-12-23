import type { useForecastRankings } from "@/api/queries";
import type { ForecastRankings, RankedForecast } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { formatReturn, formatShare } from "@/lib/forecast-words";
import { formatDate, toneClass } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { usePreferences } from "@/workspace/preferences";

import { RetiredBadge } from "./model-marks";
import { leftOutText } from "./words";

interface Props {
  selected: string;
  allowExperimental: boolean;
  query: ReturnType<typeof useForecastRankings>;
}

export function RankingsSection({ selected, allowExperimental, query }: Props) {
  const { data, error, refetch } = query;
  return (
    <section aria-label="Rankings" className="border-b">
      {data ? (
        <Rankings
          rankings={data}
          selected={selected}
          showsBearish={data.bearish_tested || allowExperimental}
        />
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading rankings" />
      )}
    </section>
  );
}

function Rankings({
  rankings,
  selected,
  showsBearish,
}: {
  rankings: ForecastRankings;
  selected: string;
  showsBearish: boolean;
}) {
  const { bullish, bearish, considered, left_out, as_of, model, without_forecast } = rankings;
  if (!model) {
    return <p className="px-2.5 py-3">No model has saved a forecast this far ahead yet.</p>;
  }
  if (rankings.held_back) {
    return (
      <p className="px-2.5 py-3">
        No stock is ranked, because the model{" "}
        {model.stage === "retired" ? "is retired" : "has not been approved for use"}. To see its
        ranking anyway, turn on experimental models above.
      </p>
    );
  }
  const leftOut = leftOutText(left_out);
  return (
    <>
      <p className="px-2.5 pt-2 text-xs text-muted-foreground">
        {considered} stocks checked
        {as_of && ` on prices up to ${formatDate(as_of)}`}, by {model.id}.
        {leftOut && ` Left out: ${leftOut}.`}
        {without_forecast > 0 && ` ${without_forecast} without a forecast.`}{" "}
        {model.stage === "retired" && <RetiredBadge />}
      </p>
      <div className="@3xl:grid @3xl:grid-cols-2 @3xl:divide-x">
        <RankingTable title="Bullish" way="rise" stocks={bullish} selected={selected} />
        {showsBearish ? (
          <RankingTable title="Bearish" way="fall" stocks={bearish} selected={selected} />
        ) : (
          <div className="px-2.5 py-3">
            <h3 className="font-medium">Bearish</h3>
            <p className="text-muted-foreground">
              Not shown, because the model has not passed its own test for this list.
            </p>
          </div>
        )}
      </div>
    </>
  );
}

/** Shown only where there is room. The forecast of the selected stock has these as well. */
const WIDE = "num hidden @2xl:table-cell";

function RankingTable({
  title,
  way,
  stocks,
  selected,
}: {
  title: string;
  way: "rise" | "fall";
  stocks: readonly RankedForecast[];
  selected: string;
}) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  const first = stocks[0]?.forecast;
  if (!first) {
    return (
      <div className="px-2.5 py-3">
        <h3 className="font-medium">{title}</h3>
        <p className="text-muted-foreground">
          No stock passed the limits for an expected {way}. That is a normal answer.
        </p>
      </div>
    );
  }
  return (
    <div className="@container min-w-0">
      <table className="data-table">
        <caption className="px-2.5 pt-3 pb-1 text-left">
          <span className="font-medium">{title}</span>{" "}
          <span className="text-xs text-muted-foreground">expected to {way}</span>
        </caption>
        <thead>
          <tr>
            <th scope="col">Stock</th>
            <th scope="col" className={WIDE}>
              Before costs
            </th>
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
            const { expected_return, net_expected_return } = forecast;
            return (
              <tr key={forecast.id} className={cn("relative", isSelected && "bg-accent")}>
                <td className="w-full max-w-0">
                  {/* The button covers the whole row, so a click anywhere selects it. */}
                  <button
                    type="button"
                    aria-current={isSelected || undefined}
                    title={key}
                    onClick={() => setSymbol(key)}
                    className="block w-full truncate text-left font-semibold outline-none after:absolute after:inset-0 focus-visible:after:inset-ring-2 focus-visible:after:inset-ring-ring"
                  >
                    <span aria-hidden className="font-normal text-muted-foreground">
                      {rank}{" "}
                    </span>
                    {labelOf(key)}
                  </button>
                </td>
                <td className={cn(WIDE, toneClass(expected_return))}>
                  {formatReturn(expected_return)}
                </td>
                <td className={cn("num", toneClass(net_expected_return))}>
                  {formatReturn(net_expected_return)}
                </td>
                <td className="num">{formatShare(forecast.probability)}</td>
                <td className={WIDE}>{formatShare(forecast.probability_target)}</td>
                <td className={WIDE}>{formatShare(forecast.probability_loss)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
