import type { ModelReport } from "@/api/types";

import { score, share } from "./words";

const SIZE = 120;
const at = (value: number) => value * SIZE;

interface Props {
  title: string;
  calibration: ModelReport["calibration"][number];
}

/** What it said against what happened. On the diagonal, both are the same. */
export function CalibrationPlot({ title, calibration: { error, limit, groups } }: Props) {
  const isWithin = error !== null && error <= limit;
  return (
    <figure className="grid gap-1">
      <figcaption>
        {title}
        <span className="block text-xs text-muted-foreground">
          Average gap {score(error)}, {isWithin ? "within" : "over"} the limit of {limit}
        </span>
      </figcaption>
      <svg
        viewBox={`-4 -4 ${SIZE + 8} ${SIZE + 8}`}
        aria-hidden
        className="w-full max-w-48 rounded-sm border"
      >
        <line x1={0} y1={SIZE} x2={SIZE} y2={0} className="stroke-border" strokeDasharray="3 3" />
        {groups.map(({ forecast, actual, low, high }) => (
          <g key={forecast}>
            {low !== null && high !== null && (
              <line
                x1={at(forecast)}
                x2={at(forecast)}
                y1={SIZE - at(low)}
                y2={SIZE - at(high)}
                className="stroke-muted-foreground"
              />
            )}
            <circle cx={at(forecast)} cy={SIZE - at(actual)} r={2.5} className="fill-foreground" />
          </g>
        ))}
      </svg>
      <details>
        <summary className="cursor-pointer rounded-sm text-xs text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring">
          As a table
        </summary>
        <table className="data-table">
          <caption className="sr-only">{title}: said and happened</caption>
          <thead>
            <tr>
              <th scope="col" className="num">
                Said
              </th>
              <th scope="col" className="num">
                Happened
              </th>
            </tr>
          </thead>
          <tbody>
            {groups.map(({ forecast, actual }) => (
              <tr key={forecast}>
                <td className="num">{share(forecast, false)}</td>
                <td className="num">{share(actual, false)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
