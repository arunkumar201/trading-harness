import type { BacktestReport } from "@/api/types";
import {
  formatDate,
  formatInrWhole,
  formatPercent,
  formatPrice,
  formatQuantity,
} from "@/lib/format";

import { toPercent, tradedDays } from "./comparison";
import { fall } from "./metrics";

/** Only for a run that a risk limit stopped: what it did while it traded, and over every day. */
export function PeriodsTable({ report }: { report: BacktestReport }) {
  const { metrics, figures } = report;
  const whole = figures?.whole_period;
  if (!whole || !figures.stopped_on) return null;
  const rows = [
    {
      name: "While it traded",
      from: whole.from,
      to: figures.stopped_on,
      sessions: tradedDays(report).length,
      cagr: metrics.net_cagr,
      deepest: metrics.net_max_drawdown,
      sharpe: metrics.net_sharpe,
      value: metrics.final_net_value,
    },
    {
      name: "Whole period",
      from: whole.from,
      to: whole.to,
      sessions: whole.sessions,
      cagr: whole.metrics.annual_return,
      deepest: whole.metrics.max_drawdown,
      sharpe: whole.metrics.sharpe,
      value: whole.metrics.final_value,
    },
  ];
  return (
    <div
      // Scrolls, so the keyboard must be able to reach it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      role="region"
      aria-label="Periods of the test"
      className="overflow-x-auto border-b outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
    >
      <table className="data-table" aria-label="While it traded, and the whole period">
        <caption className="px-2.5 pt-3 pb-1 text-left font-medium">
          The numbers above end on the day a risk limit stopped trading. Stocks still held kept
          moving in price after it.
        </caption>
        <thead>
          <tr>
            <th scope="col">Period</th>
            <th scope="col">From</th>
            <th scope="col">To</th>
            {["Sessions", "Yearly return", "Largest fall", "Sharpe ratio", "Final value"].map(
              (name) => (
                <th key={name} scope="col" className="num">
                  {name}
                </th>
              ),
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ name, from, to, sessions, cagr, deepest, sharpe, value }) => (
            <tr key={name}>
              <td>{name}</td>
              <td>{formatDate(from)}</td>
              <td>{formatDate(to)}</td>
              <td className="num">{formatQuantity(sessions)}</td>
              <td className="num">{formatPercent(toPercent(cagr))}</td>
              <td className="num">{formatPercent(toPercent(fall(deepest)))}</td>
              <td className="num">{formatPrice(sharpe)}</td>
              <td className="num">{formatInrWhole(value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
