import { emaTracker, macdTracker, rsiTracker, smaTracker, type Tracker } from "./trackers";

export interface StudyValues {
  sma20: number | null;
  sma50: number | null;
  ema200: number | null;
  rsi14: number | null;
  macd: number | null;
  signal: number | null;
  histogram: number | null;
}

export type StudyKey = keyof StudyValues;

/**
 * Indicator values for every bar. The trackers stop one bar short of the end, so a tick on the last
 * bar costs the same however long the history is.
 */
export class Studies {
  readonly values: StudyValues[] = [];
  private last: number | null = null;
  private readonly trackers = {
    sma20: smaTracker(20),
    sma50: smaTracker(50),
    ema200: emaTracker(200),
    rsi14: rsiTracker(14),
    macd: macdTracker(12, 26, 9),
  };

  constructor(closes: readonly number[]) {
    for (const close of closes) this.append(close);
  }

  /** The last bar has a new close. */
  update(close: number): void {
    if (this.last === null) return;
    this.last = close;
    this.values[this.values.length - 1] = this.read(close);
  }

  /** The last bar is finished and a new one starts. */
  append(close: number): void {
    if (this.last !== null) {
      for (const tracker of Object.values(this.trackers) as Tracker<unknown>[]) {
        tracker.push(this.last);
      }
    }
    this.last = close;
    this.values.push(this.read(close));
  }

  private read(close: number): StudyValues {
    const { macd, ...single } = this.trackers;
    return {
      sma20: single.sma20.peek(close),
      sma50: single.sma50.peek(close),
      ema200: single.ema200.peek(close),
      rsi14: single.rsi14.peek(close),
      ...macd.peek(close),
    };
  }
}
