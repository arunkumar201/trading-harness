import type { Quote } from "../../types";
import { at, nearestTick, toRupees } from "../money";
import type { MinuteBars } from "./minutes";
import type { Random } from "./random";
import type { SessionClock } from "./session";

const PULL = 0.15;
const NOISE = 0.00025;
/** The most shares in one trade, for a stock on NSE. */
export const MAX_LOT = 50;

/**
 * One symbol in the current session. `bars` starts as the plan for the whole day. As time passes,
 * trades overwrite the plan, so quotes and bars of every size come from the same numbers.
 */
export class LiveSymbol {
  readonly symbol: string;
  readonly previousClose: number;
  readonly bars: MinuteBars;
  last: number;
  /** The minute that is trading now. Later bars are plan only and must not be shown. */
  minute = -1;
  private high = 0;
  private low = Infinity;
  private volume = 0;
  private time = 0;
  private readonly maxLot: number;
  private plan = { open: 0, close: 0, volume: 0 };

  constructor(symbol: string, previousClose: number, bars: MinuteBars, maxLot: number) {
    this.symbol = symbol;
    this.previousClose = previousClose;
    this.bars = bars;
    this.last = previousClose;
    this.maxLot = maxLot;
  }

  /**
   * Moves to the clock's minute. Minutes nobody watched happened as planned, and then the answer is
   * true, because the price has jumped.
   */
  advance({ minute, fraction, time }: SessionClock): boolean {
    this.time = Math.max(this.time, time);
    if (minute <= this.minute) return false;
    const missed = this.minute < 0 || minute - this.minute > 1;
    for (let i = this.minute + 1; i < minute; i++) {
      this.include(at(this.bars.high, i), at(this.bars.low, i), at(this.bars.volume, i));
    }
    this.plan = {
      open: at(this.bars.open, minute),
      close: at(this.bars.close, minute),
      volume: at(this.bars.volume, minute),
    };
    const start = missed ? this.plan.open : this.last;
    this.minute = minute;
    this.bars.open[minute] = start;
    this.bars.high[minute] = start;
    this.bars.low[minute] = start;
    this.bars.volume[minute] = 0;
    this.trade(start, 0);
    if (missed) this.trade(this.target(fraction), Math.round(this.plan.volume * fraction));
    return missed;
  }

  /** One trade: a small random step that leans towards the planned path. */
  move(fraction: number, random: Random): void {
    const noise = random.gauss() * Math.max(this.last * NOISE, 2.5);
    const price = this.last + PULL * (this.target(fraction) - this.last) + noise;
    const due = Math.round(this.plan.volume * fraction) - at(this.bars.volume, this.minute);
    this.trade(nearestTick(price), Math.max(1 + Math.floor(random.next() * this.maxLot), due));
  }

  quote(): Quote {
    return {
      symbol: this.symbol,
      last: toRupees(this.last),
      open: toRupees(at(this.bars.open, 0)),
      high: toRupees(this.high),
      low: toRupees(this.low),
      prev_close: toRupees(this.previousClose),
      volume: this.volume,
      time: this.time,
    };
  }

  private target(fraction: number): number {
    return nearestTick(this.plan.open + (this.plan.close - this.plan.open) * fraction);
  }

  private trade(price: number, shares: number): void {
    const { bars, minute } = this;
    this.last = price;
    bars.close[minute] = price;
    bars.high[minute] = Math.max(at(bars.high, minute), price);
    bars.low[minute] = Math.min(at(bars.low, minute), price);
    bars.volume[minute] = at(bars.volume, minute) + shares;
    this.include(price, price, shares);
  }

  private include(high: number, low: number, volume: number): void {
    this.high = Math.max(this.high, high);
    this.low = Math.min(this.low, low);
    this.volume += volume;
  }
}
