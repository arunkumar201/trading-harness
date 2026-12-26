import type { CostBreakdown, Fold } from "@/api/types";
import { formatSession, formatInrWhole, formatPercent, formatPrice, toneClass } from "@/lib/format";

import { toPercent } from "./comparison";

const captionClass = "px-2.5 pt-3 pb-1 text-left font-medium";

export function FoldsTable({ folds }: { folds: readonly Fold[] }) {
  if (!folds.length) {
    return (
      <p className="p-3 text-muted-foreground">The dates were too short for separate periods.</p>
    );
  }
  return (
    <div
      // Scrolls, so the keyboard must be able to reach it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      role="region"
      aria-label="Test periods"
      className="overflow-x-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
    >
      <table className="data-table">
        <caption className={captionClass}>Each test period on its own</caption>
        <thead>
          <tr>
            <th scope="col">Period</th>
            <th scope="col" className="num">
              After costs
            </th>
            <th scope="col" className="num">
              Benchmark
            </th>
            <th scope="col" className="num">
              Difference
            </th>
            <th scope="col" className="num">
              Sharpe
            </th>
          </tr>
        </thead>
        <tbody>
          {folds.map((fold) => {
            const { net_return, benchmark_return } = fold;
            const difference =
              net_return === null || benchmark_return === null
                ? null
                : net_return - benchmark_return;
            return (
              <tr key={fold.fold}>
                <td>
                  {formatSession(fold.test_start)} to {formatSession(fold.test_end)}
                </td>
                <td className={`num ${toneClass(net_return)}`}>
                  {formatPercent(toPercent(net_return))}
                </td>
                <td className={`num ${toneClass(benchmark_return)}`}>
                  {formatPercent(toPercent(benchmark_return))}
                </td>
                <td className={`num ${toneClass(difference)}`}>
                  {formatPercent(toPercent(difference))}
                </td>
                <td className="num">{formatPrice(fold.net_sharpe)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

const COSTS: { key: keyof CostBreakdown; title: string }[] = [
  { key: "brokerage", title: "Brokerage" },
  { key: "stt", title: "Securities transaction tax" },
  { key: "exchange", title: "Exchange charges" },
  { key: "sebi", title: "SEBI fee" },
  { key: "gst", title: "GST" },
  { key: "stamp_duty", title: "Stamp duty" },
  { key: "dp", title: "Depository charge" },
  { key: "slippage", title: "Slippage" },
];

export function CostsTable({ costs }: { costs: CostBreakdown }) {
  // The quick estimate leaves the depository charge out.
  const rows = COSTS.filter(({ key }) => key !== "dp" || costs.dp).map(({ key, title }) => ({
    key,
    title,
    amount: costs[key] ?? 0,
  }));
  const total = rows.reduce((sum, { amount }) => sum + amount, 0);
  return (
    <table className="data-table">
      <caption className={captionClass}>Where the costs went</caption>
      <thead>
        <tr>
          <th scope="col">Cost</th>
          <th scope="col" className="num">
            Amount
          </th>
          <th scope="col" className="num">
            Share
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ key, title, amount }) => (
          <tr key={key}>
            <td>{title}</td>
            <td className="num">{formatInrWhole(amount)}</td>
            <td className="num">
              {formatPercent(total > 0 ? (amount / total) * 100 : null, { signed: false })}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
