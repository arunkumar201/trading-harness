import type { Bar, Quote, Timeframe } from "@/api/types";

import { applyQuote, keepNewerBars } from "./live-bar";
import { Studies } from "./studies";

/** The bars on screen with their indicators, kept up to date by quotes. Knows nothing of drawing. */
export class ChartModel {
  readonly symbol: string;
  readonly timeframe: Timeframe;
  readonly bars: Bar[];
  readonly studies: Studies;
  /**
   * The last quote whose volume is in the bars. Null after a fresh load: a quote kept from before may
   * be old, and counting from it would add shares that the loaded bars already hold.
   */
  private counted: Quote | null;

  constructor(
    symbol: string,
    timeframe: Timeframe,
    loaded: readonly Bar[],
    before: ChartModel | null = null,
  ) {
    this.symbol = symbol;
    this.timeframe = timeframe;
    const same = before?.shows(symbol, timeframe) ? before : null;
    this.bars = same ? keepNewerBars(loaded, same.bars) : [...loaded];
    this.studies = new Studies(this.bars.map((bar) => bar.close));
    this.counted = same?.counted ?? null;
  }

  shows(symbol: string, timeframe: Timeframe): boolean {
    return this.symbol === symbol && this.timeframe === timeframe;
  }

  /** Shows a price that arrived before the bars did. Later volume is not counted from it. */
  start(quote: Quote): void {
    if (this.apply(quote)) this.counted = null;
  }

  /** Adds a quote to the last bar or starts a new one. False when it changes nothing. */
  apply(quote: Quote): boolean {
    const last = this.bars.at(-1);
    if (!last || quote.symbol !== this.symbol) return false;
    const next = applyQuote(last, this.counted, quote, this.timeframe);
    if (!next) return false;
    this.counted = quote;
    if (next.isNew) {
      this.bars.push(next.bar);
      this.studies.append(next.bar.close);
    } else {
      this.bars[this.bars.length - 1] = next.bar;
      this.studies.update(next.bar.close);
    }
    return true;
  }
}
