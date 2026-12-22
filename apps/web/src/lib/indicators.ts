/**
 * Technical indicators. Each returns one value per input, with null until there is enough history,
 * so results line up with the bars they came from.
 */

export type Series = (number | null)[];

export function sma(values: readonly number[], period: number): Series {
  assertPeriod(period);
  const out: Series = [];
  for (let i = 0; i < values.length; i++) {
    if (i < period - 1) {
      out.push(null);
      continue;
    }
    let sum = 0;
    // Summed afresh each time: a running total picks up rounding error over long histories.
    for (let j = i - period + 1; j <= i; j++) sum += values[j] ?? 0;
    out.push(sum / period);
  }
  return out;
}

/** Seeded with the simple average of the first `period` values, as charting packages do. */
export function ema(values: readonly number[], period: number): Series {
  assertPeriod(period);
  const out: Series = [];
  const weight = 2 / (period + 1);
  let previous: number | null = null;
  let seed = 0;
  values.forEach((value, i) => {
    if (previous === null) {
      seed += value;
      if (i === period - 1) previous = seed / period;
    } else {
      previous += (value - previous) * weight;
    }
    out.push(previous);
  });
  return out;
}

/** Wilder's RSI, 0 to 100. A series that never moves is 50. */
export function rsi(values: readonly number[], period = 14): Series {
  assertPeriod(period);
  const out: Series = values.length ? [null] : [];
  let gain = 0;
  let loss = 0;
  for (let i = 1; i < values.length; i++) {
    const change = (values[i] ?? 0) - (values[i - 1] ?? 0);
    const up = Math.max(change, 0);
    const down = Math.max(-change, 0);
    if (i <= period) {
      gain += up / period;
      loss += down / period;
    } else {
      gain = (gain * (period - 1) + up) / period;
      loss = (loss * (period - 1) + down) / period;
    }
    if (i < period) out.push(null);
    else out.push(gain + loss === 0 ? 50 : (100 * gain) / (gain + loss));
  }
  return out;
}

export interface Macd {
  macd: Series;
  signal: Series;
  histogram: Series;
}

export function macd(values: readonly number[], fast = 12, slow = 26, signalPeriod = 9): Macd {
  const quick = ema(values, fast);
  const steady = ema(values, slow);
  const line = quick.map((value, i) => {
    const other = steady[i];
    return value === null || other === null || other === undefined ? null : value - other;
  });
  const start = line.findIndex((value) => value !== null);
  const known = line.filter((value) => value !== null);
  const signal: Series =
    start < 0
      ? line.map(() => null)
      : [...Array.from({ length: start }, () => null), ...ema(known, signalPeriod)];
  const histogram = line.map((value, i) => {
    const other = signal[i];
    return value === null || other === null || other === undefined ? null : value - other;
  });
  return { macd: line, signal, histogram };
}

function assertPeriod(period: number): void {
  if (!Number.isInteger(period) || period < 1) throw new RangeError("period must be 1 or more");
}
