import type { BacktestReport } from "@/api/types";
import { formatDate, formatInrWhole } from "@/lib/format";

import { COSTS_INFO, STRATEGY_INFO } from "./strategies";

export interface SetupItem {
  name: string;
  value: string;
  /** Whether two runs must agree on it before their results can be set side by side. */
  mustMatch: boolean;
}

/** The days that were traded, which can start later than the person asked for. */
function testedDates({ equity, spec }: BacktestReport): string {
  const from = equity[0]?.date ?? spec.start;
  const to = equity.at(-1)?.date ?? spec.end;
  return `${from ? formatDate(from) : "first day"} to ${to ? formatDate(to) : "last day"}`;
}

function stocks({ spec }: BacktestReport): string {
  if (!spec.symbols?.length) return "All";
  // In one order, so the same stocks named in another order are the same.
  return [...new Set(spec.symbols)].toSorted().join(", ");
}

function prices({ meta }: BacktestReport): string {
  const until = meta.as_of ? `, up to ${formatDate(meta.as_of)}` : "";
  const adjusted = meta.adjusted ? "adjusted" : "not adjusted";
  return `${meta.source}${until}, ${adjusted} for splits and bonuses${meta.synthetic ? ", sample data" : ""}`;
}

const item = (name: string, value: string, mustMatch = false): SetupItem => ({
  name,
  value,
  mustMatch,
});

/** How a run was set up, in words. The run card and the comparison both read it from here. */
export function setupOf(report: BacktestReport): SetupItem[] {
  const { spec } = report;
  return [
    item("Strategy", STRATEGY_INFO[spec.strategy]?.title ?? spec.strategy),
    item("Lookback", `${spec.lookback} sessions`),
    item("Stocks held", String(spec.top_n)),
    item("Rebalance", `Every ${spec.rebalance_days} sessions`),
    item(
      "Worked out",
      report.engine === "paper" ? "With orders on the paper account" : "As a quick estimate",
      true,
    ),
    item("Prices", prices(report), true),
    item("Stocks to pick from", stocks(report), true),
    item("Dates", testedDates(report), true),
    item("Charges", COSTS_INFO[spec.costs]?.title ?? spec.costs, true),
    item("Slippage", `${spec.slippage_bps} bps`, true),
    item("Starting capital", formatInrWhole(spec.initial_capital), true),
  ];
}
