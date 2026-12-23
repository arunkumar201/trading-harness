import { beforeEach, describe, expect, it } from "vitest";

import { useChartSettings } from "@/features/chart/settings";

import { usePreferences } from "../preferences";
import { applyLayout, currentLayout, readLayout } from "./layout";
import { useLayouts } from "./store";

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  useChartSettings.setState(useChartSettings.getInitialState(), true);
  useLayouts.setState({ saved: [] });
});

const file = (extra: object = {}) => ({
  version: 1,
  name: "Morning",
  panels: ["screener", "news"],
  ...extra,
});

describe("a layout", () => {
  it("comes back as it was on a computer with other settings", () => {
    usePreferences.setState({ leftTab: "screener", dockTab: "orders", timeframe: "15m" });
    useChartSettings.getState().setStyle("line");
    useChartSettings.getState().setIndicator("macd", true);
    const sent = JSON.stringify(currentLayout("  Morning "));

    usePreferences.setState(usePreferences.getInitialState(), true);
    useChartSettings.setState(useChartSettings.getInitialState(), true);
    const layout = readLayout(JSON.parse(sent));
    expect(layout.name).toBe("Morning");
    expect(applyLayout(layout)).toEqual([]);
    expect(usePreferences.getState()).toMatchObject({
      leftTab: "screener",
      dockTab: "orders",
      timeframe: "15m",
    });
    expect(useChartSettings.getState()).toMatchObject({
      style: "line",
      indicators: { macd: true, volume: true },
    });
  });

  it("holds no stock and no watchlist", () => {
    const text = JSON.stringify(currentLayout("Morning"));
    expect(text).not.toContain("RELIANCE");
  });

  it("skips a panel it doesn't know, names it once and opens the rest", () => {
    const layout = readLayout(file({ panels: ["heatmap", "news", "heatmap", "toString"] }));
    expect(applyLayout(layout)).toEqual(["heatmap", "toString"]);
    expect(usePreferences.getState()).toMatchObject({ leftTab: "watchlist", dockTab: "news" });
    // Kept in the layout, for a version that has the panel.
    expect(layout.panels).toContain("heatmap");
  });

  it("leaves out values that make no sense", () => {
    const layout = readLayout(
      file({
        panels: ["news", 7],
        sizes: { columns: { left: 20, centre: 80 }, centre: { chart: 500 }, right: { a: "50" } },
        chart: {
          timeframe: "2d",
          style: "bars",
          indicators: { rsi: false, macd: "yes", moon: true },
        },
      }),
    );
    expect(layout).toEqual({
      version: 1,
      name: "Morning",
      panels: ["news"],
      sizes: { columns: { left: 20, centre: 80 } },
      chart: { indicators: { rsi: false } },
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
});

describe("saved layouts", () => {
  it("replaces one of the same name, whatever its capitals", () => {
    const { save } = useLayouts.getState();
    save(currentLayout("Morning"));
    save({ ...currentLayout("morning"), panels: ["news"] });
    expect(useLayouts.getState().saved).toEqual([
      expect.objectContaining({ name: "morning", panels: ["news"] }),
    ]);
  });

  it("are still there after a reload, without the broken ones", async () => {
    localStorage.setItem(
      "harness.layouts",
      JSON.stringify({ version: 1, state: { saved: [file(), { name: "broken" }] } }),
    );
    await useLayouts.persist.rehydrate();
    expect(useLayouts.getState().saved.map(({ name }) => name)).toEqual(["Morning"]);
  });
});
