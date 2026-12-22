import type { DataMeta } from "../types";

const unique = (values: string[]): string[] => [...new Set(values)];

/** One description for data put together from several answers. If any part is synthetic, it all is. */
export function mergeMeta(parts: readonly DataMeta[]): DataMeta {
  const dates = parts.flatMap(({ as_of }) => (as_of ? [as_of] : [])).sort();
  return {
    source: unique(parts.map(({ source }) => source)).join(", "),
    as_of: dates.at(-1) ?? null,
    adjusted: parts.every(({ adjusted }) => adjusted),
    synthetic: parts.some(({ synthetic }) => synthetic),
    issues: unique(parts.flatMap(({ issues }) => issues)),
  };
}
