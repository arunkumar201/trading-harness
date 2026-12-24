import { cleanName, LAYOUT_VERSION, LONGEST_NAME, sameName } from "@/api/layout";
import type { Layout } from "@/api/types";
import { INDICATORS, useChartSettings, type IndicatorSettings } from "@/features/chart/settings";

import { isPanelId } from "../panels";
import {
  DOCK_TABS,
  OLD_PANELS,
  placeOf,
  tabFor,
  useIntents,
  usePreferences,
  type AnyPanel,
  type OldPanel,
} from "../preferences";
import { readArrangement } from "../sections";
import { applySizes, readSizes } from "./sizes";

const isKnown = (id: string): id is AnyPanel | OldPanel =>
  isPanelId(id) || OLD_PANELS.some((old) => old === id);

const byPlace =
  (order: readonly string[]) =>
  (a: string, b: string): number =>
    order.indexOf(a) - order.indexOf(b);

/** For a copy: the name, or the first of "Morning 2", "Morning 3" that is still free. */
export function freeName(name: string, taken: readonly string[]): string {
  for (let number = 1; ; number += 1) {
    const end = number === 1 ? "" : ` ${number}`;
    const free = `${cleanName([...name].slice(0, LONGEST_NAME - end.length).join(""))}${end}`;
    if (!taken.some((other) => sameName(other, free))) return free;
  }
}

/** Which tabs of the dock stand in the row, in which order. */
export const readTabs = (names: readonly string[] = []) =>
  DOCK_TABS.filter((id) => names.includes(id)).sort(byPlace(names));

/** The screen as it is now. */
export function currentLayout(name: string): Layout {
  const { leftTab, dockTab, rightTab, dockPinned, sections, timeframe } = usePreferences.getState();
  const { style, indicators } = useChartSettings.getState();
  return {
    version: LAYOUT_VERSION,
    name: cleanName(name),
    panels: [leftTab, dockTab, rightTab],
    sizes: readSizes(),
    chart: { timeframe, style, indicators },
    // The tabs of the dock are a place too: which ones stand in the row, and in which order.
    sections: { ...sections, dock: dockPinned },
  };
}

/** Puts a layout on the screen. Answers with the panels it had to skip. */
export function applyLayout({ panels, sizes, chart, sections }: Layout): string[] {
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
  const arrangement = readArrangement(sections);
  const pinned = sections?.["dock"];
  usePreferences.setState({
    isArranged: true,
    sizes,
    ...(arrangement && { sections: arrangement }),
    ...(pinned && {
      dockPinned: readTabs(pinned),
    }),
  });
  applySizes(sizes);
  // Sections that were moved or shown are drawn first, and take their sizes after that.
  if (arrangement) requestAnimationFrame(() => applySizes(sizes));
  return [...new Set(panels.filter((id) => !isKnown(id)))];
}
