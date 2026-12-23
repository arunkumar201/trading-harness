import { describe, expect, it } from "vitest";

import type { Timeframe } from "@/api/types";

import { day, ist, makeBar } from "../fixtures";
import type { Drawing } from "./drawing";
import { barIndexAt, movePoint, priceStep, shapeOf } from "./geometry";

// Monday 21 to Wednesday 23 December 2026.
const DAILY = ["2026-12-21", "2026-12-22", "2026-12-23"].map((date) => makeBar(day(date), 100));
const HOURLY = ["2026-12-22", "2026-12-23"].flatMap((date) =>
  ["09:15", "10:15", "11:15"].map((clock) => makeBar(ist(`${date}T${clock}`), 100)),
);
const WEEKLY = ["2026-12-14", "2026-12-21"].map((date) => makeBar(day(date), 100));

describe("the bar of a saved time", () => {
  it.each<[string, number, typeof DAILY, Timeframe, number]>([
    ["a day on its own bars", day("2026-12-22"), DAILY, "1d", 1],
    ["a minute on daily bars", ist("2026-12-22T11:20"), DAILY, "1d", 1],
    ["a minute on hourly bars", ist("2026-12-23T10:40"), HOURLY, "1h", 4],
    ["a day on hourly bars is its first hour", day("2026-12-23"), HOURLY, "1h", 3],
    ["the first day that is loaded", day("2026-12-22"), HOURLY, "1h", 0],
    ["a day before the loaded hours", day("2026-12-21"), HOURLY, "1h", -1],
    ["a day after the loaded hours", day("2026-12-24"), HOURLY, "1h", 6],
    ["a day on weekly bars", day("2026-12-23"), WEEKLY, "1w", 1],
  ])("%s", (_, time, bars, timeframe, index) => {
    expect(barIndexAt(time, bars, timeframe)).toBe(index);
  });
});

const drawn = (kind: "trend" | "range", from: string, to: string): Drawing => ({
  id: "a",
  kind,
  from: { time: day(from), price: 90 },
  to: { time: day(to), price: 110 },
});

describe("what is shown on a timeframe", () => {
  it("keeps a trend line only when both its points are loaded", () => {
    expect(shapeOf(drawn("trend", "2026-12-22", "2026-12-23"), HOURLY, "1h")).toEqual({
      kind: "trend",
      from: { index: 0, price: 90 },
      to: { index: 3, price: 110 },
    });
    expect(shapeOf(drawn("trend", "2026-12-21", "2026-12-23"), HOURLY, "1h")).toBeNull();
  });

  it("cuts a range at the edge, and leaves it out when all of it is outside", () => {
    expect(shapeOf(drawn("range", "2026-12-21", "2026-12-23"), HOURLY, "1h")).toMatchObject({
      from: { index: 0 },
      to: { index: 3 },
    });
    expect(shapeOf(drawn("range", "2026-12-17", "2026-12-18"), HOURLY, "1h")).toBeNull();
    expect(shapeOf(drawn("range", "2026-12-24", "2026-12-25"), HOURLY, "1h")).toBeNull();
  });

  it("shows a level wherever there are bars", () => {
    const level: Drawing = { id: "a", kind: "level", price: 95 };
    expect(shapeOf(level, HOURLY, "1h")).toEqual({ kind: "level", price: 95 });
    expect(shapeOf(level, [], "1h")).toBeNull();
  });
});

it("moves a point by bars and prices, and stops at the edges", () => {
  const point = { time: day("2026-12-22"), price: 100 };
  const move = (bars: number, price: number) => movePoint(point, { bars, price }, DAILY, "1d");
  expect(move(1, 0.05)).toEqual({ time: day("2026-12-23"), price: 100.05 });
  expect(move(9, 0).time).toBe(day("2026-12-23"));
  expect(move(-9, 0).time).toBe(day("2026-12-21"));
  expect(move(0, -100).price).toBe(100);
});

it("takes price steps in whole ticks that suit the prices in view", () => {
  expect(priceStep([makeBar(1, 100), makeBar(2, 198)])).toBeCloseTo(2);
  expect(priceStep([makeBar(1, 100, { high: 100, low: 100 })])).toBe(0.05);
  expect(priceStep([])).toBe(0.05);
});
