import type { ForecastHistory, ForecastView } from "@/api/types";
import { formatChance, formatReturn } from "@/lib/forecast-words";
import { formatSession, toneClass } from "@/lib/format";
import { cn } from "@/lib/utils";

import { StageBadge } from "./experimental-switch";
import { useExperimental } from "./url-params";

const RESULT: Record<ForecastView["result"], string> = {
  waiting: "Not over",
  right: "Right",
  wrong: "Wrong",
  none: "No result",
};

/** Past forecasts for one stock, with what followed. */
export function History({ name, data }: { name: string; data: ForecastHistory }) {
  const [allowExperimental] = useExperimental();
  const stageOf = ({ model_id }: ForecastView) =>
    data.models.find(({ id }) => id === model_id)?.stage ?? "candidate";
  const shown = data.forecasts.filter(
    (forecast) => allowExperimental || stageOf(forecast) === "active",
  );
  const hidden = data.forecasts.length - shown.length;
  return (
    <>
      {shown.length > 0 && (
        <div
          // Nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          role="region"
          aria-label={`History of ${name}`}
          className="-mx-2.5 max-h-72 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
        >
          <table className="data-table" aria-label={`Past forecasts for ${name}`}>
            <thead>
              <tr>
                <th scope="col">Prices up to</th>
                <th scope="col" className="num">
                  Chance
                </th>
                <th scope="col" className="num">
                  Followed
                </th>
                <th scope="col">Result</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((forecast) => (
                <tr key={forecast.id}>
                  <td className="whitespace-normal!">
                    {formatSession(forecast.as_of)} <StageBadge stage={stageOf(forecast)} />
                    {forecast.late && (
                      <span className="text-xs text-muted-foreground"> Made late</span>
                    )}
                  </td>
                  <td className="num">{formatChance(forecast.probability)}</td>
                  <td className={cn("num", toneClass(forecast.actual_return))}>
                    {forecast.actual_return === null ? "–" : formatReturn(forecast.actual_return)}
                  </td>
                  <td>{RESULT[forecast.result]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!data.forecasts.length && <p className="text-muted-foreground">None is saved yet.</p>}
      {hidden > 0 && (
        <p className="pt-1 text-xs text-muted-foreground">
          {hidden} by models that are not in use {hidden === 1 ? "is" : "are"} hidden.
        </p>
      )}
    </>
  );
}
