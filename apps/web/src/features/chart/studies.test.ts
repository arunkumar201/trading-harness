import { expect, it } from "vitest";

import { ema, macd, rsi, sma } from "@/lib/indicators";

import { Studies, type StudyKey } from "./studies";

const closes = Array.from({ length: 260 }, (_, i) => 100 + 12 * Math.sin(i / 7) + (i % 5) - i / 40);

function expectSame(studies: Studies, values: readonly number[]) {
  const reference = macd(values);
  const expected: Record<StudyKey, (number | null)[]> = {
    sma20: sma(values, 20),
    sma50: sma(values, 50),
    ema200: ema(values, 200),
    rsi14: rsi(values, 14),
    macd: reference.macd,
    signal: reference.signal,
    histogram: reference.histogram,
  };
  for (const key of Object.keys(expected) as StudyKey[]) {
    expect(studies.values).toHaveLength(values.length);
    studies.values.forEach((row, i) => {
      const want = expected[key][i] ?? null;
      if (want === null) expect(row[key], `${key} at ${i}`).toBeNull();
      else expect(row[key], `${key} at ${i}`).toBeCloseTo(want, 8);
    });
  }
}

it("matches lib/indicators over the whole history", () => {
  expectSame(new Studies(closes), closes);
});

it("matches after ticks on the last bar and new bars", () => {
  const values = closes.slice(0, 240);
  const studies = new Studies(values);
  for (const close of closes.slice(240)) {
    studies.update(close + 9);
    studies.update(close - 4);
    values[values.length - 1] = close - 4;
    studies.append(close);
    values.push(close);
  }
  expectSame(studies, values);
});

it("has 50 for a price that never moves, and copes with no bars", () => {
  expect(new Studies(Array.from({ length: 20 }, () => 5)).values.at(-1)?.rsi14).toBe(50);
  const empty = new Studies([]);
  empty.update(3);
  expect(empty.values).toEqual([]);
});
