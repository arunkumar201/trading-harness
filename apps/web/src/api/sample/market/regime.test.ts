import { expect, it } from "vitest";

import { testApi } from "../testing";
import { regimeOf } from "./regime";

/** Moves of `size` up and down in turn, on top of a steady `drift`. */
const levels = (count: number, drift: number, size: (day: number) => number) => {
  let level = 100;
  return Array.from({ length: count }, (_, day) => {
    level *= 1 + drift + (day % 2 ? 1 : -1) * size(day);
    return level;
  });
};
const calm = () => 0.005;

it.each([
  ["bullish", levels(252, 0.002, calm)],
  ["bearish", levels(252, -0.002, calm)],
  ["sideways", levels(252, 0, calm)],
  // Rising as well, but volatile wins.
  ["volatile", levels(252, 0.002, (day) => (day < 230 ? 0.005 : 0.02))],
  ["unknown", levels(99, 0.002, calm)],
])("calls the market %s", (state, index) => {
  const found = regimeOf(index);
  expect(found.state).toBe(state);
  expect(found.sessions).toBe(index.length);
  expect(found.trend_pct === null).toBe(state === "unknown");
});

it("describes the index of the sample market, marked as sample", async () => {
  const regime = await testApi().getRegime();
  expect(regime.state).not.toBe("unknown");
  expect(regime.meta).toMatchObject({ synthetic: true, as_of: "2026-12-22" });
});
