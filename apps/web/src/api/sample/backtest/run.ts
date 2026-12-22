import type { BacktestReport, BacktestSpec } from "../../types";
import type { SampleMarket } from "../market/market";
import { wait } from "../async";
import { sampleMeta } from "../meta";
import { backtestMetrics, walkForward } from "./metrics";
import { pricePanel, type PricePanel } from "./panel";
import { chooseTargets } from "./signals";
import { buyAndHold, simulate } from "./simulate";
import { checkSpec, FREE, testRange } from "./spec";

/** Paise are enough on a chart, and shorter numbers make a saved run much smaller. */
const rounded = (value: number) => Math.round(value * 100) / 100;

const SLICE_MS = 20;

async function allTargets(
  panel: PricePanel,
  spec: BacktestSpec,
  { from, to }: { from: number; to: number },
  signal: AbortSignal | undefined,
): Promise<Map<number, number[]>> {
  const targets = new Map<number, number[]>();
  let started = performance.now();
  for (let day = from; day <= to; day += spec.rebalance_days) {
    targets.set(day, chooseTargets(panel, day, spec));
    if (performance.now() - started < SLICE_MS) continue;
    await wait(1, signal);
    started = performance.now();
  }
  return targets;
}

/** Works in short slices with a rest between them, so prices keep moving while a test runs. */
export async function runBacktest(
  market: SampleMarket,
  spec: BacktestSpec,
  signal?: AbortSignal,
): Promise<BacktestReport> {
  checkSpec(spec, (symbol) => market.has(symbol));
  const symbols = spec.symbols
    ? [...new Set(spec.symbols)]
    : market.instruments.map(({ symbol }) => symbol);
  const panel = pricePanel(market, symbols);
  const range = testRange(panel.dates, spec);
  const capital = spec.initial_capital;

  // Taken now, because a new session may open during a rest.
  const meta = sampleMeta(market.session);
  const targets = await allTargets(panel, spec, range, signal);
  const net = simulate(panel, targets, capital, range, {
    charges: spec.costs !== FREE,
    slippageBps: spec.slippage_bps,
  });
  await wait(1, signal);
  const gross = simulate(panel, targets, capital, range, { charges: false, slippageBps: 0 });
  const benchmark = buyAndHold(panel, capital, range);
  const dates = panel.dates.slice(range.from, range.to + 1);

  const warnings = [
    "These prices are simulated, so the result says nothing about real markets.",
    "The benchmark buys every symbol in the test once and pays no costs.",
  ];
  if (range.movedStart) {
    warnings.push(`The test starts on ${dates[0]}, the first day with enough history.`);
  }
  if (spec.strategy !== "equal_weight" && spec.top_n >= symbols.length) {
    warnings.push("It holds every symbol all the time, so the signal makes no difference.");
  }

  return {
    spec,
    metrics: backtestMetrics(net, gross, capital),
    costs: net.costs,
    equity: dates.map((date, i) => ({
      date,
      gross: rounded(gross.equity[i] ?? 0),
      net: rounded(net.equity[i] ?? 0),
      benchmark: rounded(benchmark[i] ?? 0),
    })),
    folds: walkForward(dates, net.equity, benchmark, capital),
    warnings,
    meta,
  };
}
