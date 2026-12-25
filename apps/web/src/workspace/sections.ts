/** Where a section can stand. `top` is the full width; the rest are the columns of a wide window. */
export const COLUMNS = ["left", "centre", "right"] as const;
export type Column = (typeof COLUMNS)[number];
export type Region = "top" | Column;

export const SECTIONS = ["strip", "markets", "movers", "chart", "dock", "trade", "ai"] as const;
export type SectionId = (typeof SECTIONS)[number];

/** Which sections are on the screen, and in which order. One that is in no list is hidden. */
export type Arrangement = Record<Region, SectionId[]>;

/** Market first, then the stock, then the order. */
export const DEFAULT_ARRANGEMENT: Arrangement = {
  top: ["strip"],
  left: ["markets", "movers"],
  centre: ["chart", "dock"],
  right: ["trade", "ai"],
};

export const SECTION_TITLE: Record<SectionId, string> = {
  strip: "Market summary",
  markets: "Watchlist and screener",
  movers: "Movers and sectors",
  chart: "Chart",
  dock: "Portfolio and research",
  trade: "Order ticket",
  ai: "AI view and chat",
};

const REGIONS = ["top", ...COLUMNS] as const;

const isSection = (id: unknown): id is SectionId => SECTIONS.some((item) => item === id);
const isColumnSection = (id: SectionId) => id !== "strip";

export const regionOf = (sections: Arrangement, id: SectionId): Region | null =>
  REGIONS.find((region) => sections[region].includes(id)) ?? null;

export const hiddenSections = (sections: Arrangement): SectionId[] =>
  SECTIONS.filter((id) => !regionOf(sections, id));

const homeOf = (id: SectionId): Region => regionOf(DEFAULT_ARRANGEMENT, id) ?? "centre";

export function hideSection(sections: Arrangement, id: SectionId): Arrangement {
  const region = regionOf(sections, id);
  if (!region) return sections;
  return { ...sections, [region]: sections[region].filter((item) => item !== id) };
}

/** Puts a hidden section back where it stands in the usual layout. One that shows stays where it is. */
export function showSection(sections: Arrangement, id: SectionId): Arrangement {
  if (regionOf(sections, id)) return sections;
  const home = homeOf(id);
  const usual = DEFAULT_ARRANGEMENT[home];
  const before = usual.slice(0, usual.indexOf(id));
  const at = sections[home].findLastIndex((item) => before.includes(item)) + 1;
  return { ...sections, [home]: sections[home].toSpliced(at, 0, id) };
}

/** Hides these and shows every other one. The same object when that changes nothing. */
export function hideExactly(sections: Arrangement, hidden: readonly SectionId[]): Arrangement {
  return SECTIONS.reduce(
    (now, id) => (hidden.includes(id) ? hideSection(now, id) : showSection(now, id)),
    sections,
  );
}

/** One place up or down in its column. */
export function shiftSection(sections: Arrangement, id: SectionId, by: -1 | 1): Arrangement {
  const region = regionOf(sections, id);
  if (!region) return sections;
  const from = sections[region].indexOf(id);
  const other = sections[region][from + by];
  if (!other) return sections;
  return { ...sections, [region]: sections[region].with(from, other).with(from + by, id) };
}

/** To a place in a column: before `before`, or at the end. For a section that was dragged there. */
export function placeSection(
  sections: Arrangement,
  id: SectionId,
  to: Column,
  before: SectionId | null = null,
): Arrangement {
  if (!isColumnSection(id) || before === id) return sections;
  const without = hideSection(sections, id);
  const at = before ? without[to].indexOf(before) : -1;
  return { ...without, [to]: without[to].toSpliced(at < 0 ? without[to].length : at, 0, id) };
}

/** To the end of another column. */
export function moveSection(sections: Arrangement, id: SectionId, to: Column): Arrangement {
  return sections[to].includes(id) ? sections : placeSection(sections, id, to);
}

/**
 * Reads what a browser, a file or the backend kept. Drops what this version doesn't have, what is
 * there twice and what stands where it can't. Null when it is no arrangement at all.
 */
export function readArrangement(value: unknown): Arrangement | null {
  if (typeof value !== "object" || value === null) return null;
  const given = value as Partial<Record<Region, unknown>>;
  const seen = new Set<SectionId>();
  const read = (region: Region): SectionId[] => {
    const ids = given[region];
    if (!Array.isArray(ids)) return [];
    return ids.filter((id: unknown): id is SectionId => {
      if (!isSection(id) || seen.has(id) || isColumnSection(id) === (region === "top"))
        return false;
      seen.add(id);
      return true;
    });
  };
  if (!REGIONS.some((region) => Array.isArray(given[region]))) return null;
  return { top: read("top"), left: read("left"), centre: read("centre"), right: read("right") };
}
