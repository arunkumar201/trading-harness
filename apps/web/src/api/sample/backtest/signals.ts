import type { BacktestSpec } from "../../types";
import { at } from "../money";
import type { PricePanel } from "./panel";

type Signal = Pick<BacktestSpec, "strategy" | "lookback" | "top_n">;

/**
 * The symbols to hold from the opening of `day`, by place in the panel. It reads closes up to the
 * day before and nothing later, because at the opening nobody knows more.
 */
export function chooseTargets(panel: PricePanel, day: number, spec: Signal): number[] {
  const all = panel.symbols.map((_, i) => i);
  if (spec.strategy === "equal_weight") return all;
  const score = spec.strategy === "momentum" ? pastReturn : belowAverage;
  return all
    .map((index) => ({ index, score: score(panel.close[index] ?? [], day - 1, spec.lookback) }))
    .sort((a, b) => b.score - a.score || a.index - b.index)
    .slice(0, spec.top_n)
    .map(({ index }) => index);
}

function pastReturn(close: ArrayLike<number>, end: number, lookback: number): number {
  return at(close, end) / at(close, end - lookback) - 1;
}

/** How many standard deviations the last close is under the average. */
function belowAverage(close: ArrayLike<number>, end: number, lookback: number): number {
  let sum = 0;
  for (let i = end - lookback + 1; i <= end; i++) sum += at(close, i);
  const mean = sum / lookback;
  let squares = 0;
  for (let i = end - lookback + 1; i <= end; i++) squares += (at(close, i) - mean) ** 2;
  const deviation = Math.sqrt(squares / lookback);
  return deviation === 0 ? 0 : (mean - at(close, end)) / deviation;
}
