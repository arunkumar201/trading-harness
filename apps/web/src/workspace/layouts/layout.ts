import { TIMEFRAMES, type Timeframe } from "@/api/types";
import {
  INDICATORS,
  useChartSettings,
  type ChartStyle,
  type IndicatorSettings,
} from "@/features/chart/settings";

import { isPanelId } from "../panels";
import { tabFor, usePreferences } from "../preferences";
import { applySizes, readSizes, type Sizes } from "./sizes";

export const LAYOUT_VERSION = 1;
export const LONGEST_NAME = 60;
const MOST_PANELS = 50;

/**
 * A saved layout as JSON. It holds no stock, watchlist or order. Raise the version when an old
 * reader would get a new layout wrong. A new panel or a new field needs no new version.
 */
export interface Layout {
  version: typeof LAYOUT_VERSION;
  name: string;
  /** The panels in front. They stay text, so a layout keeps a panel that this version lacks. */
  panels: string[];
  sizes: Record<string, Sizes>;
  chart: {
    timeframe?: Timeframe;
    style?: ChartStyle;
    indicators: Partial<IndicatorSettings>;
  };
}

/** Why something is not a layout, in words for the person who added it. */
export class LayoutError extends Error {}

type Json = Record<string, unknown>;
const isObject = (value: unknown): value is Json =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const objectOr = (value: unknown): Json => (isObject(value) ? value : {});

export const cleanName = (name: string): string => name.trim().slice(0, LONGEST_NAME).trim();

/** Sizes must be shares of a whole. Anything else would break the screen. */
function readGroup(value: unknown): Sizes | null {
  const parts = Object.entries(objectOr(value));
  const good = parts.every(
    (part): part is [string, number] =>
      typeof part[1] === "number" && part[1] >= 0 && part[1] <= 100,
  );
  if (!good || !parts.length) return null;
  const total = parts.reduce((sum, [, share]) => sum + share, 0);
  return Math.abs(total - 100) < 1 ? Object.fromEntries(parts) : null;
}

function readChart(value: unknown): Layout["chart"] {
  const { timeframe, style, indicators } = objectOr(value);
  const chart: Layout["chart"] = { indicators: {} };
  const known = TIMEFRAMES.find((item) => item === timeframe);
  if (known) chart.timeframe = known;
  if (style === "candles" || style === "line") chart.style = style;
  for (const { id } of INDICATORS) {
    const on = objectOr(indicators)[id];
    if (typeof on === "boolean") chart.indicators[id] = on;
  }
  return chart;
}

/** Reads a layout from outside. Throws a `LayoutError` when it is not one. */
export function readLayout(value: unknown): Layout {
  if (!isObject(value) || typeof value["version"] !== "number") {
    throw new LayoutError("This is not a saved layout.");
  }
  if (value["version"] > LAYOUT_VERSION) {
    throw new LayoutError("This layout comes from a newer version of the app.");
  }
  const name = typeof value["name"] === "string" ? cleanName(value["name"]) : "";
  const { panels } = value;
  if (value["version"] !== LAYOUT_VERSION || !name || !Array.isArray(panels)) {
    throw new LayoutError("This is not a saved layout.");
  }
  const sizes: Layout["sizes"] = {};
  for (const [group, parts] of Object.entries(objectOr(value["sizes"]))) {
    const read = readGroup(parts);
    if (read) sizes[group] = read;
  }
  return {
    version: LAYOUT_VERSION,
    name,
    panels: panels.filter((id): id is string => typeof id === "string").slice(0, MOST_PANELS),
    sizes,
    chart: readChart(value["chart"]),
  };
}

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
  useChartSettings.setState(({ style, indicators }) => ({
    style: chart.style ?? style,
    indicators: { ...indicators, ...chart.indicators },
  }));
  applySizes(sizes);
  return [...new Set(panels.filter((id) => !isPanelId(id)))];
}
