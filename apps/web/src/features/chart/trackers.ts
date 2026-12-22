/**
 * Indicators that take one close at a time. They give the same numbers as lib/indicators, which the
 * tests check, but they can answer "what if the last close is this" without the whole history.
 */
export interface Tracker<T> {
  /** The value if the next close is `value`. Changes nothing. */
  peek(value: number): T;
  /** Adds a finished close. */
  push(value: number): void;
}

export function smaTracker(period: number): Tracker<number | null> {
  const recent: number[] = [];
  return {
    peek(value) {
      if (recent.length < period - 1) return null;
      return recent.reduce((sum, item) => sum + item, value) / period;
    },
    push(value) {
      recent.push(value);
      if (recent.length > period - 1) recent.shift();
    },
  };
}

export function emaTracker(period: number): Tracker<number | null> {
  const weight = 2 / (period + 1);
  let count = 0;
  let seed = 0;
  let previous: number | null = null;
  const peek = (value: number): number | null => {
    if (previous !== null) return previous + (value - previous) * weight;
    return count === period - 1 ? (seed + value) / period : null;
  };
  return {
    peek,
    push(value) {
      previous = peek(value);
      count += 1;
      seed += value;
    },
  };
}

export function rsiTracker(period: number): Tracker<number | null> {
  let before: number | null = null;
  let changes = 0;
  let gain = 0;
  let loss = 0;
  const next = (value: number) => {
    const change = value - (before ?? value);
    const up = Math.max(change, 0);
    const down = Math.max(-change, 0);
    return changes < period
      ? { gain: gain + up / period, loss: loss + down / period }
      : {
          gain: (gain * (period - 1) + up) / period,
          loss: (loss * (period - 1) + down) / period,
        };
  };
  return {
    peek(value) {
      if (before === null || changes + 1 < period) return null;
      const now = next(value);
      const total = now.gain + now.loss;
      return total === 0 ? 50 : (100 * now.gain) / total;
    },
    push(value) {
      if (before !== null) {
        ({ gain, loss } = next(value));
        changes += 1;
      }
      before = value;
    },
  };
}

export interface MacdValues {
  macd: number | null;
  signal: number | null;
  histogram: number | null;
}

export function macdTracker(fast: number, slow: number, period: number): Tracker<MacdValues> {
  const quick = emaTracker(fast);
  const steady = emaTracker(slow);
  const average = emaTracker(period);
  const line = (value: number): number | null => {
    const a = quick.peek(value);
    const b = steady.peek(value);
    return a === null || b === null ? null : a - b;
  };
  return {
    peek(value) {
      const macd = line(value);
      const signal = macd === null ? null : average.peek(macd);
      return {
        macd,
        signal,
        histogram: macd === null || signal === null ? null : macd - signal,
      };
    },
    push(value) {
      const macd = line(value);
      if (macd !== null) average.push(macd);
      quick.push(value);
      steady.push(value);
    },
  };
}
