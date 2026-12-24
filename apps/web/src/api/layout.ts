import { TIMEFRAMES, type Layout } from "./types";

export const LAYOUT_VERSION = 1;
export const LONGEST_NAME = 60;
export const MOST_LAYOUTS = 30;
const MOST_PANELS = 50;
const PLAIN_NAME = /^[A-Za-z0-9_.-]{1,40}$/;

/** Why something is not a layout, in words for the person who added it. */
export class LayoutError extends Error {}

type Json = Record<string, unknown>;
const isObject = (value: unknown): value is Json =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const isPlainName = (value: unknown): value is string =>
  typeof value === "string" && PLAIN_NAME.test(value);
const fieldsOf = (value: unknown): [string, unknown][] =>
  isObject(value) ? Object.entries(value).filter(([name]) => PLAIN_NAME.test(name)) : [];

/** Counted in whole characters, so that an emoji is never cut in half. */
export const cleanName = (name: string): string =>
  [...name.replace(/\p{Cc}+/gu, " ").trim()].slice(0, LONGEST_NAME).join("").trim();

/** Upper and lower case count as the same name, because the search box can't tell them apart. */
export const sameName = (a: string, b: string): boolean => a.toLowerCase() === b.toLowerCase();

/** Sizes must be shares of a whole. Anything else would break the screen. */
function readGroup(value: unknown): Record<string, number> | null {
  const parts = fieldsOf(value);
  const good = parts.every(
    (part): part is [string, number] =>
      typeof part[1] === "number" && part[1] >= 0 && part[1] <= 100,
  );
  if (!good || !parts.length) return null;
  const total = parts.reduce((sum, [, share]) => sum + share, 0);
  return Math.abs(total - 100) < 1 ? Object.fromEntries(parts) : null;
}

function readChart(value: unknown): Layout["chart"] {
  const { timeframe, style, indicators } = isObject(value) ? value : {};
  return {
    timeframe: TIMEFRAMES.find((item) => item === timeframe) ?? null,
    style: style === "candles" || style === "line" ? style : null,
    indicators: Object.fromEntries(
      fieldsOf(indicators).filter(
        (entry): entry is [string, boolean] => typeof entry[1] === "boolean",
      ),
    ),
  };
}

/** What stands in each place. Null when the layout says nothing about it. */
function readSections(value: unknown): Layout["sections"] {
  if (!isObject(value)) return null;
  return Object.fromEntries(
    fieldsOf(value).map(([place, items]) => [
      place,
      Array.isArray(items) ? items.filter(isPlainName).slice(0, MOST_PANELS) : [],
    ]),
  );
}

/** Reads a layout from a file or a backend. Throws a `LayoutError` when it is not one. */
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
  for (const [group, parts] of fieldsOf(value["sizes"])) {
    const read = readGroup(parts);
    if (read) sizes[group] = read;
  }
  return {
    version: LAYOUT_VERSION,
    name,
    panels: panels.filter(isPlainName).slice(0, MOST_PANELS),
    sizes,
    chart: readChart(value["chart"]),
    sections: readSections(value["sections"]),
  };
}

/** One layout that can't be read must not take the others with it. */
export const readLayouts = (values: readonly unknown[]): Layout[] =>
  values.flatMap((value) => {
    try {
      return [readLayout(value)];
    } catch {
      return [];
    }
  });
