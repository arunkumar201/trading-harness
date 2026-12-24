import { beforeEach, describe, expect, it } from "vitest";

import { readLayout } from "@/api/layout";
import { useChartSettings } from "@/features/chart/settings";

import { useIntents, usePreferences } from "../preferences";
import { DEFAULT_ARRANGEMENT, hideSection, shiftSection } from "../sections";
import { applyLayout, currentLayout } from "./layout";

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  useChartSettings.setState(useChartSettings.getInitialState(), true);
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

  it("keeps what is on the screen where a layout says nothing, or names an unknown indicator", () => {
    const chart = { indicators: { rsi: false, moon: true } };
    applyLayout(readLayout(file({ chart })));
    expect(usePreferences.getState().timeframe).toBe("1d");
    const { style, indicators } = useChartSettings.getState();
    expect(style).toBe("candles");
    expect(indicators).toMatchObject({ rsi: false, volume: true });
    expect(indicators).not.toHaveProperty("moon");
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

  it("keeps which sections show, where they stand and the tabs under the chart", () => {
    const sections = shiftSection(hideSection(DEFAULT_ARRANGEMENT, "movers"), "chart", 1);
    usePreferences.setState({ sections, dockPinned: ["news", "positions"] });
    const saved = readLayout(JSON.parse(JSON.stringify(currentLayout("Morning"))));

    usePreferences.setState(usePreferences.getInitialState(), true);
    applyLayout(saved);
    expect(usePreferences.getState()).toMatchObject({
      sections,
      dockPinned: ["news", "positions"],
    });
    // A layout from before there were sections leaves them as they are.
    applyLayout(readLayout(file()));
    expect(usePreferences.getState().sections).toEqual(sections);
  });

  it("keeps which integration is open", () => {
    window.history.replaceState(null, "", "/?integration_panel=vibe_factors");
    const saved = readLayout(JSON.parse(JSON.stringify(currentLayout("Factors"))));
    applyLayout(saved);
    expect(useIntents.getState().integration).toEqual({ id: "vibe_factors" });
  });

  it("opens a view of Positions for a panel that became one", () => {
    expect(applyLayout(readLayout(file({ panels: ["risk"] })))).toEqual([]);
    expect(usePreferences.getState().dockTab).toBe("positions");
    expect(useIntents.getState().portfolio).toEqual({ view: "limits" });
  });
});
