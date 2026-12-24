import { parseAsStringLiteral } from "nuqs";

export const SOURCES = ["sample", "nse", "bse", "announcements"] as const;
export type Source = (typeof SOURCES)[number];

/** `data_source`: the one whose missing days and bad rows are open. */
export const SOURCE_PARAM = parseAsStringLiteral(SOURCES);
