import type { ForecastModel } from "@/api/types";
import { formatShare, recordText } from "@/lib/forecast-words";
import { formatDate, formatQuantity } from "@/lib/format";

import { range } from "./forecast-section";
import { RetiredBadge } from "./model-marks";

/** Whether the model's chances fit what happened. */
export function CalibrationSection({ model }: { model: ForecastModel }) {
  const { track_record: record } = model;
  const { calibration, since, waiting, without_result, late } = record;
  return (
    <section aria-label={`Track record of ${model.id}`} className="border-b py-2">
      <div className="px-2.5">
        <h3 className="flex flex-wrap items-center gap-x-2 font-medium wrap-anywhere">
          Track record of {model.id}
          {model.stage === "retired" && <RetiredBadge />}
        </h3>
        <p>{recordText(record)}</p>
        <p className="text-xs text-muted-foreground">
          {since && `Counted since ${formatDate(since)}. `}
          Right means that a gain followed a chance of 50% or more, or none followed a lower one.
          Stocks left out of the ranking count too. {formatQuantity(waiting)} forecasts are not over
          yet.
          {without_result > 0 && ` ${formatQuantity(without_result)} ended without a result.`}
          {late > 0 && ` ${formatQuantity(late)} were made too late to count.`}
        </p>
      </div>
      {calibration.length > 0 && (
        <table className="data-table">
          <caption className="px-2.5 pt-2 pb-1 text-left text-xs text-muted-foreground">
            In a good model the two shares are close.
          </caption>
          <thead>
            <tr>
              <th scope="col">Chance it gave</th>
              <th scope="col" className="num">
                Forecasts
              </th>
              <th scope="col" className="num">
                On average
              </th>
              <th scope="col" className="num">
                A gain followed
              </th>
              <th scope="col" className="num hidden @lg:table-cell">
                95% range
              </th>
            </tr>
          </thead>
          <tbody>
            {calibration.map((group) => (
              <tr key={group.low}>
                <td>{range(group.low, group.high)}</td>
                <td className="num">{formatQuantity(group.forecasts)}</td>
                <td className="num">{formatShare(group.mean_probability)}</td>
                <td className="num">{formatShare(group.gain_share)}</td>
                <td className="num hidden @lg:table-cell">
                  {formatShare(group.gain_low)} to {formatShare(group.gain_high)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
