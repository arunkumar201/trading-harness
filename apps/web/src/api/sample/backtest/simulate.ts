import { exchangeOf } from "@/lib/instrument";
import type { CostBreakdown, Side } from "../../types";
import { deliveryCharges } from "../charges";
import { at } from "../money";
import type { PricePanel } from "./panel";

export interface Friction {
  charges: boolean;
  slippageBps: number;
}

export interface Simulation {
  /** Account value at each close, from the first day to the last. */
  equity: number[];
  costs: CostBreakdown;
  /** Rupees bought plus rupees sold. */
  traded: number;
}

const NO_COSTS: CostBreakdown = {
  brokerage: 0,
  stt: 0,
  exchange: 0,
  sebi: 0,
  gst: 0,
  stamp_duty: 0,
  slippage: 0,
};

/** Whole shares, moved to the chosen symbols at the opening price of each day in `targets`. */
export function simulate(
  panel: PricePanel,
  targets: ReadonlyMap<number, readonly number[]>,
  capital: number,
  range: { from: number; to: number },
  friction: Friction,
): Simulation {
  const costs = { ...NO_COSTS };
  const shares = panel.symbols.map(() => 0);
  const slip = friction.slippageBps / 10_000;
  const equity: number[] = [];
  let cash = capital;
  let traded = 0;

  const price = (side: Side, open: number) => open * (side === "BUY" ? 1 + slip : 1 - slip);
  const exchanges = panel.symbols.map(exchangeOf);
  const chargesOn = (index: number, day: number, side: Side, value: number) =>
    deliveryCharges({
      side,
      value,
      exchange: exchanges[index] ?? "NSE",
      date: panel.dates[day] ?? "",
    });
  const feesOn = (index: number, day: number, side: Side, value: number) =>
    friction.charges ? sum(Object.values(chargesOn(index, day, side, value))) : 0;

  const trade = (index: number, day: number, side: Side, quantity: number, open: number) => {
    if (quantity <= 0) return;
    const value = quantity * price(side, open);
    if (friction.charges) {
      const charges = chargesOn(index, day, side, value);
      costs.stt += charges.stt;
      costs.exchange += charges.exchange;
      costs.sebi += charges.sebi;
      costs.gst += charges.gst;
      costs.stamp_duty += charges.stamp_duty;
    }
    costs.slippage += quantity * open * slip;
    traded += value;
    cash += (side === "BUY" ? -value : value) - feesOn(index, day, side, value);
    shares[index] = at(shares, index) + (side === "BUY" ? quantity : -quantity);
  };

  const rebalance = (day: number, chosen: ReadonlySet<number>) => {
    const opens = panel.open.map((open) => at(open, day));
    const worth = cash + sum(opens.map((open, i) => open * at(shares, i)));
    const each = chosen.size ? worth / chosen.size : 0;
    const wanted = opens.map((open, i) => (chosen.has(i) ? Math.floor(each / open) : 0));
    // Sells first: what they bring in pays for the buys.
    opens.forEach((open, i) => trade(i, day, "SELL", at(shares, i) - at(wanted, i), open));
    opens.forEach((open, i) => {
      const unit = price("BUY", open);
      const affordable = Math.floor(cash / (unit + feesOn(i, day, "BUY", unit)));
      trade(i, day, "BUY", Math.min(at(wanted, i) - at(shares, i), affordable), open);
    });
  };

  for (let day = range.from; day <= range.to; day++) {
    const chosen = targets.get(day);
    if (chosen) rebalance(day, new Set(chosen));
    equity.push(cash + sum(panel.close.map((close, i) => at(close, day) * at(shares, i))));
  }
  return { equity, costs, traded };
}

export const sum = (values: readonly number[]): number =>
  values.reduce((total, value) => total + value, 0);

/** The same money in every symbol on the first morning, then left alone, with no costs. */
export function buyAndHold(
  panel: PricePanel,
  capital: number,
  { from, to }: { from: number; to: number },
): number[] {
  const each = capital / panel.symbols.length;
  return Array.from({ length: to - from + 1 }, (_, i) =>
    sum(
      panel.close.map((close, s) => (each * at(close, from + i)) / at(panel.open[s] ?? [], from)),
    ),
  );
}
