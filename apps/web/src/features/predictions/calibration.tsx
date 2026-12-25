import type { ForecastModel } from "@/api/types";
import { chanceRange, formatChance, formatReturn, sessionsText } from "@/lib/forecast-words";
import { formatDate, formatQuantity } from "@/lib/format";

/** From before its first forecast. It fills no gap in the record, so it stands apart from it. */
function Test({
  test: { sessions, net_per_period, low, high, failed_checks },
  horizon,
}: {
  test: NonNullable<ForecastModel["test"]>;
  horizon: number;
}) {
  // Money that is not used earns nothing, so a model without a single pick made exactly 0.
  const pickedNothing = net_per_period === 0 && low === 0 && high === 0;
  return (
    <p className="mt-1 text-xs text-muted-foreground">
      Before its first forecast it was tested on {formatQuantity(sessions)} past sessions that it
      had not seen.
      {pickedNothing && " In all of them it found no stock worth buying after costs."}
      {!pickedNothing &&
        net_per_period !== null &&
        ` Its picks made ${formatReturn(net_per_period)} over ${sessionsText(horizon)} after costs${
          low !== null && high !== null
            ? `, or somewhere from ${formatReturn(low)} to ${formatReturn(high)} with 90% confidence`
            : ""
        }.`}{" "}
      {failed_checks > 0
        ? `It failed ${failed_checks} of the checks for approval.`
        : "It passed every check for approval."}
    </p>
  );
}

/** Whether the model's chances fit what happened. */
export function Calibration({ model, horizon }: { model: ForecastModel; horizon: number }) {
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
      {model.test && <Test test={model.test} horizon={horizon} />}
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
              {/* On two lines where a narrow panel has no room for one. */}
              <th scope="col" className="num whitespace-normal">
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
