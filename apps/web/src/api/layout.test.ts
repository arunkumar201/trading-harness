import { expect, it } from "vitest";

import { cleanName, readLayout } from "./layout";
import { SampleLayouts } from "./sample/layouts";
import type { Layout } from "./types";

const file = (extra: object = {}) => ({
  version: 1,
  name: "Morning",
  panels: ["screener", "news"],
  ...extra,
});

it("leaves out values that make no sense", () => {
  const layout = readLayout(
    file({
      panels: ["news", 7, "two words"],
      sizes: { columns: { left: 20, centre: 80 }, centre: { chart: 500 }, right: { a: "50" } },
      chart: {
        timeframe: "2d",
        style: "bars",
        indicators: { rsi: false, macd: "yes", moon: true },
      },
      sections: { left: ["movers", 3, "two words"], right: "ai" },
    }),
  );
  expect(layout).toEqual({
    version: 1,
    name: "Morning",
    panels: ["news"],
    sizes: { columns: { left: 20, centre: 80 } },
    chart: { timeframe: null, style: null, indicators: { rsi: false, moon: true } },
    sections: { left: ["movers"], right: [] },
  });
});

it.each([
  ["another file", { name: "x" }],
  ["a list", []],
  ["nothing", null],
  ["a layout with no name", file({ name: "  " })],
  ["a layout with no panels", file({ panels: undefined })],
])("refuses %s", (_, value) => {
  expect(() => readLayout(value)).toThrow("This is not a saved layout.");
});

it("says when a layout is from a newer version", () => {
  expect(() => readLayout(file({ version: 2 }))).toThrow(/newer version/);
});

it("makes a name that every backend takes", () => {
  expect(cleanName("  My\n\tlayout ")).toBe("My layout");
  expect(cleanName("🙂".repeat(70))).toBe("🙂".repeat(60));
});

const layout = (name: string, panels: string[] = []): Layout => readLayout(file({ name, panels }));

it("keeps sample layouts by name, whatever the capitals, also after a reload", () => {
  const layouts = new SampleLayouts(localStorage);
  layouts.save(layout("Morning"));
  layouts.save(layout("Evening"));
  layouts.save(layout("morning", ["news"]));
  const again = new SampleLayouts(localStorage);
  expect(again.list()).toEqual([layout("Evening"), layout("morning", ["news"])]);
  again.remove("MORNING");
  expect(again.list()).toEqual([layout("Evening")]);
  expect(() => again.remove("Morning")).toThrow("There is no layout with that name.");
});
