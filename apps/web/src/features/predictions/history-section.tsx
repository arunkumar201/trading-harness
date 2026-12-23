import type { useForecastHistory } from "@/api/queries";
import type { ForecastView } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { formatReturn, formatShare } from "@/lib/forecast-words";
import { formatDate, toneClass } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";

const RESULT: Record<ForecastView["result"], string> = {
  waiting: "Not over yet",
  right: "Right",
  wrong: "Wrong",
  none: "No result",
};

interface Props {
  symbol: string;
  query: ReturnType<typeof useForecastHistory>;
}

/** Past forecasts for the selected stock, with what followed. */
export function HistorySection({ symbol, query }: Props) {
  const { data, error, refetch } = query;
  const name = labelOf(symbol);
  return (
    <section aria-label={`Past forecasts for ${name}`} className="border-b">
      {data ? (
        data.forecasts.length > 0 && <History name={name} forecasts={data.forecasts} />
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading past forecasts" rows={3} />
      )}
    </section>
  );
}

function History({ name, forecasts }: { name: string; forecasts: readonly ForecastView[] }) {
  return (
    // Nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div tabIndex={0} role="region" aria-label={`History of ${name}`} className={SCROLL_AREA}>
      <table className="data-table">
        <caption className="px-2.5 pt-3 pb-1 text-left font-medium">
          Past forecasts for {name}
        </caption>
        <thead>
          <tr>
            <th scope="col">Prices up to</th>
            <th scope="col" className="num">
              Chance of a gain
            </th>
            <th scope="col" className="num">
              What followed
            </th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {forecasts.map((forecast) => (
            <tr key={forecast.id}>
              <td>
                {formatDate(forecast.as_of)}
                {forecast.model_retired && (
                  <span className="text-xs text-destructive"> Retired model</span>
                )}
                {forecast.late && <span className="text-xs text-destructive"> Made late</span>}
              </td>
              <td className="num">{formatShare(forecast.probability)}</td>
              <td className={cn("num", toneClass(forecast.actual_return))}>
                {forecast.actual_return === null ? "–" : formatReturn(forecast.actual_return)}
              </td>
              <td>{RESULT[forecast.result]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const SCROLL_AREA =
  "max-h-72 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset";
