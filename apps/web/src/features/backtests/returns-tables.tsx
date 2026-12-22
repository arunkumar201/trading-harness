import type { EquityPoint } from "@/api/types";
import { formatDate, formatPercent, toneClass } from "@/lib/format";
import { computeMonthlyReturns, computeTopDrawdowns } from "@/vendor/vibe-trading/tearsheet";

import { toPercent } from "./comparison";

interface ReturnsProps {
  equity: readonly EquityPoint[];
  capital: number;
}

const MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");
const SHOWN_FALLS = 5;

const netCurve = (equity: readonly EquityPoint[]) =>
  equity.map(({ date, net }) => ({ time: date, equity: net }));

export function MonthlyTable({ equity, capital }: ReturnsProps) {
  const returns = computeMonthlyReturns(netCurve(equity), capital);
  const years = [...new Set(returns.map(({ year }) => year))];
  if (!years.length) return null;
  return (
    <div
      // Scrolls, so the keyboard must be able to reach it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      role="region"
      aria-label="Return each month"
      className="overflow-x-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
    >
      <table className="data-table">
        <caption className="px-2.5 pt-3 pb-1 text-left font-medium">
          Return each month, after costs
        </caption>
        <thead>
          <tr>
            <th scope="col">Year</th>
            {MONTHS.map((month) => (
              <th key={month} scope="col" className="num">
                {month}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {years.map((year) => (
            <tr key={year}>
              <td>{year}</td>
              {MONTHS.map((month, index) => {
                const found = returns.find(
                  (item) => item.year === year && item.month === index + 1,
                );
                return (
                  <td key={month} className={`num ${toneClass(found?.ret)}`}>
                    {formatPercent(toPercent(found?.ret))}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function FallsTable({ equity, capital }: ReturnsProps) {
  const falls = computeTopDrawdowns(netCurve(equity), SHOWN_FALLS, capital);
  if (!falls.length) return null;
  return (
    <table className="data-table">
      <caption className="px-2.5 pt-3 pb-1 text-left font-medium">Largest falls</caption>
      <thead>
        <tr>
          <th scope="col">From</th>
          <th scope="col">Recovered</th>
          <th scope="col" className="num">
            Fall
          </th>
        </tr>
      </thead>
      <tbody>
        {falls.map((fall) => (
          <tr key={fall.peakTime}>
            <td>{formatDate(fall.peakTime)}</td>
            <td>{fall.recoveryTime ? formatDate(fall.recoveryTime) : "Not yet"}</td>
            <td className="num text-down">{formatPercent(toPercent(fall.depth))}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
