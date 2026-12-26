import type { BacktestReport } from "@/api/types";
import { formatDate, formatSession, formatInrWhole } from "@/lib/format";

import { COSTS_INFO, STRATEGY_INFO } from "./strategies";

const UNKNOWN = "Not recorded";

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
  const until = meta.as_of ? `, up to ${formatSession(meta.as_of)}` : "";
  const adjusted = meta.adjusted ? "adjusted" : "not adjusted";
  return `${meta.source}${until}, ${adjusted} for splits and bonuses${meta.synthetic ? ", sample data" : ""}`;
}

const item = (name: string, value: string, mustMatch = false): SetupItem => ({
  name,
  value,
  mustMatch,
});

/** Says which rates too, because a broker's charges change and the two engines use different ones. */
function charges({ spec, run_card }: BacktestReport): string {
  const title = COSTS_INFO[spec.costs]?.title ?? spec.costs;
  return run_card ? `${title}, rates ${run_card.versions.charges}` : title;
}

/** The main limits. The version stands for all of them, so it tells apart any two sets. */
function riskLimits({ engine, run_card }: BacktestReport): string {
  if (engine !== "paper") return "None, a quick estimate has no limits";
  if (!run_card) return UNKNOWN;
  const { limits } = run_card.spec;
  return [
    `${formatInrWhole(limits.max_order_value)} in one order`,
    `${limits.max_position_pct}% in one stock`,
    `${limits.max_sector_pct}% in one sector`,
    `${limits.max_open_positions} stocks at once`,
    `stops after losing ${formatInrWhole(limits.max_daily_loss)} in a day`,
    `or ${limits.max_drawdown_pct}% from the peak`,
    `version ${run_card.versions.limits}`,
  ].join(", ");
}

function code({ run_card }: BacktestReport): string {
  if (!run_card) return UNKNOWN;
  const { versions, commit, uncommitted } = run_card;
  const from = commit ? `, commit ${commit.slice(0, 7)}` : "";
  return `${versions.code}${from}${uncommitted ? " with changes" : ""}`;
}

/** How a run was set up, in words. The run card and the comparison both read it from here. */
export function setupOf(report: BacktestReport): SetupItem[] {
  const { spec, strategy_version, run_card } = report;
  const strategy = STRATEGY_INFO[spec.strategy]?.title ?? spec.strategy;
  return [
    item("Strategy", strategy_version ? `${strategy}, version ${strategy_version}` : strategy),
    item("Lookback", `${spec.lookback} sessions`),
    item("Stocks held", String(spec.top_n)),
    item("Rebalance", `Every ${spec.rebalance_days} sessions`),
    item(
      "Worked out",
      report.engine === "paper" ? "With orders on the paper account" : "As a quick estimate",
      true,
    ),
    item("Prices", prices(report), true),
    // Tells apart two sets of prices from one source, such as before and after a correction. A run
    // that didn't record it is not known to differ.
    item("Price data version", run_card?.versions.data ?? UNKNOWN, Boolean(run_card)),
    item("Stocks to pick from", stocks(report), true),
    item("Dates", testedDates(report), true),
    item("Charges", charges(report), true),
    item("Slippage", `${spec.slippage_bps} bps`, true),
    item("Starting capital", formatInrWhole(spec.initial_capital), true),
    item("Risk limits", riskLimits(report), true),
    item("Code version", code(report)),
  ];
}
