import { createParser, parseAsStringLiteral } from "nuqs";

export const GROUPS = ["all", "rates", "commodities", "currency", "inflation", "india"] as const;
export type GroupChoice = (typeof GROUPS)[number];

/** `openbb_group`: which series the list has. */
export const GROUP_PARAM = parseAsStringLiteral(GROUPS).withDefault("all");

/** `openbb_series`: the one that is open. Back closes it. */
export const SERIES_PARAM = createParser<string>({
  parse: (value) => (/^[A-Z0-9_]{1,40}$/.test(value) ? value : null),
  serialize: String,
}).withOptions({ history: "push" });

/** `openbb_range`: how much of its past shows. */
export const RANGES = ["90", "365", "1825"] as const;
export type Range = (typeof RANGES)[number];
export const RANGE_PARAM = parseAsStringLiteral(RANGES).withDefault("365");
