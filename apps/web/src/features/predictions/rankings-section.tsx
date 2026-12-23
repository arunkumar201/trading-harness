import type { useStockRankings } from "@/api/tool-queries";
import type { RankedStock, StockRankings } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { formatDate, toneClass } from "@/lib/format";
import { labelOf, toKey } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { usePreferences } from "@/workspace/preferences";

import { formatReturn, formatShare, rejectedText, withheldText } from "./words";

interface Props {
  selected: string;
  allowExperimental: boolean;
  query: ReturnType<typeof useStockRankings>;
}

export function RankingsSection({ selected, allowExperimental, query }: Props) {
  const { data, error, refetch } = query;
  return (
    <section aria-label="Rankings" className="border-b">
      {data ? (
        <Rankings
          rankings={data.data}
          selected={selected}
          isHeldBack={data.data.model_status === "experimental" && !allowExperimental}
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
  isHeldBack,
}: {
  rankings: StockRankings;
  selected: string;
  isHeldBack: boolean;
}) {
  const { bullish, bearish, considered, rejected, as_of_session, note } = rankings;
  if (isHeldBack && !bullish.length && !bearish.length) {
    return (
      <p className="px-2.5 py-3">
        No stock is ranked, because the model has not passed its release checks. To see its ranking
        anyway, turn on experimental models above.
      </p>
    );
  }
  const leftOut = rejectedText(rejected);
  return (
    <>
      <p className="px-2.5 pt-2 text-xs text-muted-foreground">
        {considered} stocks checked
        {as_of_session && ` on prices up to ${formatDate(as_of_session)}`}.
        {leftOut && ` Left out: ${leftOut}.`}
      </p>
      <div className="@3xl:grid @3xl:grid-cols-2 @3xl:divide-x">
        <RankingTable
          title="Bullish"
          way="rise"
          stocks={bullish}
          selected={selected}
          withheld={withheldText(note, "bullish")}
        />
        <RankingTable
          title="Bearish"
          way="fall"
          stocks={bearish}
          selected={selected}
          withheld={withheldText(note, "bearish")}
        />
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
  withheld,
}: {
  title: string;
  way: "rise" | "fall";
  stocks: readonly RankedStock[];
  selected: string;
  /** Why the service keeps this list back, or null when it doesn't. */
  withheld: string | null;
}) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  const spec = stocks[0]?.forecast.spec;
  if (!spec) {
    return (
      <div className="px-2.5 py-3">
        <h3 className="font-medium">{title}</h3>
        <p className="text-muted-foreground">
          {withheld ??
            `No stock passed the limits for an expected ${way}. That is a normal answer.`}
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
              Touches {formatReturn(spec.target)}
            </th>
            <th scope="col" className={WIDE}>
              Touches {formatReturn(-spec.loss)}
            </th>
          </tr>
        </thead>
        <tbody>
          {stocks.map(({ rank, forecast }) => {
            const key = toKey(forecast.instrument_id);
            const isSelected = key === selected;
            const { expected_return, net_expected_return } = forecast;
            return (
              <tr key={forecast.forecast_id} className={cn("relative", isSelected && "bg-accent")}>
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
                <td className="num">{formatShare(forecast.prob_positive)}</td>
                <td className={WIDE}>{formatShare(forecast.prob_target)}</td>
                <td className={WIDE}>{formatShare(forecast.prob_loss)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
