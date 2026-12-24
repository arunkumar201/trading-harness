import type { ForecastModel } from "@/api/types";
import { chanceRange, formatChance } from "@/lib/forecast-words";
import { formatDate, formatQuantity } from "@/lib/format";

/** Whether the model's chances fit what happened. */
export function Calibration({ model }: { model: ForecastModel }) {
  const { calibration, since, sessions, right, finished, waiting, without_result, late } =
    model.track_record;
  return (
    <section aria-label={`Track record of ${model.id}`} className="@container">
      <p className="text-xs text-muted-foreground">
        {finished > 0 ? (
          <>
            {formatQuantity(right)} of {formatQuantity(finished)} finished forecasts were right
            {sessions > 0 && `, on ${sessions} different ${sessions === 1 ? "day" : "days"}`}
            {since && `, counted since ${formatDate(since)}`}.
          </>
        ) : (
          "No forecast of this model can be checked yet. A record grows as its forecasts reach their day."
        )}{" "}
        Right means that a gain followed a chance of 50% or more, or none followed a lower one.
        {waiting > 0 && ` ${formatQuantity(waiting)} are not over yet.`}
        {without_result > 0 && ` ${formatQuantity(without_result)} ended without a result.`}
        {late > 0 && ` ${formatQuantity(late)} were made too late to count.`}
      </p>
      {calibration.length > 0 && (
        <table className="data-table -mx-2.5 mt-1 w-[calc(100%+1.25rem)]!">
          <caption className="px-2.5 pb-1 text-left text-xs text-muted-foreground">
            In a good model the last two shares are close.
          </caption>
          <thead>
            <tr>
              <th scope="col">Chance</th>
              <th scope="col" className="num">
                Cases
              </th>
              <th scope="col" className="num">
                It said
              </th>
              <th scope="col" className="num">
                Gain followed
              </th>
              <th scope="col" className="num hidden @md:table-cell">
                95% range
              </th>
            </tr>
          </thead>
          <tbody>
            {calibration.map((group) => (
              <tr key={group.low}>
                <td>{chanceRange(group.low, group.high)}</td>
                <td className="num">{formatQuantity(group.forecasts)}</td>
                <td className="num">{formatChance(group.mean_probability)}</td>
                <td className="num">{formatChance(group.gain_share)}</td>
                <td className="num hidden @md:table-cell">
                  {formatChance(group.gain_low)} to {formatChance(group.gain_high)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
