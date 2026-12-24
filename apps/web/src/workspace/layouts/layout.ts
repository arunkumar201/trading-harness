import { cleanName, LAYOUT_VERSION } from "@/api/layout";
import type { Layout } from "@/api/types";
import { INDICATORS, useChartSettings, type IndicatorSettings } from "@/features/chart/settings";

import { isPanelId } from "../panels";
import { tabFor, usePreferences } from "../preferences";
import { applySizes, readSizes } from "./sizes";

/** The screen as it is now. */
export function currentLayout(name: string): Layout {
  const { leftTab, dockTab, timeframe } = usePreferences.getState();
  const { style, indicators } = useChartSettings.getState();
  return {
    version: LAYOUT_VERSION,
    name: cleanName(name),
    panels: [leftTab, dockTab],
    sizes: readSizes(),
    chart: { timeframe, style, indicators },
  };
}

/** Puts a layout on the screen. Answers with the panels it had to skip. */
export function applyLayout({ panels, sizes, chart }: Layout): string[] {
  for (const id of panels) if (isPanelId(id)) usePreferences.setState(tabFor(id));
  if (chart.timeframe) usePreferences.setState({ timeframe: chart.timeframe });
  const wanted: Partial<IndicatorSettings> = {};
  for (const { id } of INDICATORS) {
    const on = chart.indicators[id];
    if (on !== undefined) wanted[id] = on;
  }
  useChartSettings.setState(({ style, indicators }) => ({
    style: chart.style ?? style,
    indicators: { ...indicators, ...wanted },
  }));
  applySizes(sizes);
  return [...new Set(panels.filter((id) => !isPanelId(id)))];
}
