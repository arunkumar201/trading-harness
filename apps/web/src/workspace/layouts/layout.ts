import { cleanName, LAYOUT_VERSION } from "@/api/layout";
import type { Layout } from "@/api/types";
import { INDICATORS, useChartSettings, type IndicatorSettings } from "@/features/chart/settings";

import { isPanelId } from "../panels";
import {
  OLD_PANELS,
  placeOf,
  tabFor,
  useIntents,
  usePreferences,
  type AnyPanel,
  type OldPanel,
} from "../preferences";
import { applySizes, readSizes } from "./sizes";

const isKnown = (id: string): id is AnyPanel | OldPanel =>
  isPanelId(id) || OLD_PANELS.some((old) => old === id);

/** The screen as it is now. */
export function currentLayout(name: string): Layout {
  const { leftTab, dockTab, rightTab, timeframe } = usePreferences.getState();
  const { style, indicators } = useChartSettings.getState();
  return {
    version: LAYOUT_VERSION,
    name: cleanName(name),
    panels: [leftTab, dockTab, rightTab],
    sizes: readSizes(),
    chart: { timeframe, style, indicators },
  };
}

/** Puts a layout on the screen. Answers with the panels it had to skip. */
export function applyLayout({ panels, sizes, chart }: Layout): string[] {
  // An old layout names Performance and Risk, which are views of Positions now.
  for (const id of panels.filter(isKnown)) {
    const { panel, portfolio } = placeOf(id);
    usePreferences.setState(tabFor(panel));
    if (portfolio) useIntents.setState({ portfolio: { view: portfolio } });
  }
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
  return [...new Set(panels.filter((id) => !isKnown(id)))];
}
