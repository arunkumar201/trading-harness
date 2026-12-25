import type { BacktestReport } from "@/api/types";
import { formatInrWhole, formatPercent, formatPrice } from "@/lib/format";

import { toPercent, type Comparison } from "./comparison";

const percent = (fraction: number | null, signed = true) =>
  formatPercent(toPercent(fraction), { signed });

/** A fall is always shown below zero, whichever sign the backend uses. */
export const fall = (fraction: number | null) => (fraction === null ? null : -Math.abs(fraction));

/** The main results in words, beside the benchmark. */
export function metricItems({ metrics, spec }: BacktestReport, versus: Comparison) {
  return [
    {
      name: "Yearly return after costs",
      value: percent(metrics.net_cagr),
      notes: [
        `Benchmark ${percent(versus.benchmarkCagr)}`,
        `Before costs ${percent(metrics.gross_cagr)}`,
      ],
    },
    {
      name: "Largest fall",
      value: percent(fall(metrics.net_max_drawdown)),
      notes: [`Benchmark ${percent(fall(versus.benchmarkDrawdown))}`],
    },
    {
      name: "Final value",
      value: formatInrWhole(metrics.final_net_value),
      notes: [
        `Benchmark ${formatInrWhole(versus.benchmarkFinal)}`,
        `Started with ${formatInrWhole(spec.initial_capital)}`,
      ],
    },
    {
      name: "Sharpe ratio",
      value: formatPrice(metrics.net_sharpe),
      notes: ["Return for each unit of risk"],
    },
    {
      name: "Total costs",
      value: formatInrWhole(metrics.total_cost_inr),
      notes: [`Took ${percent(metrics.cost_drag, false)} a year`],
    },
    {
      name: "Turnover a year",
      value: percent(metrics.annual_turnover, false),
      notes: ["Share of the portfolio traded"],
    },
  ];
}

export function Metrics({ report, versus }: { report: BacktestReport; versus: Comparison }) {
  return (
    <dl className="grid grid-cols-2 gap-px border-b bg-border @md:grid-cols-3 @4xl:grid-cols-6">
      {metricItems(report, versus).map(({ name, value, notes }) => (
        <div key={name} className="flex min-w-0 flex-col bg-card px-3 py-1.5">
          <dt className="text-xs text-muted-foreground">{name}</dt>
          <dd className="text-base font-semibold">{value}</dd>
          {notes.map((note) => (
            <dd key={note} className="text-xs text-muted-foreground">
              {note}
            </dd>
          ))}
        </div>
      ))}
    </dl>
  );
}
