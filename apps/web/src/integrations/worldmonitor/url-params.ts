import { parseAsStringLiteral } from "nuqs";

export const KINDS = ["all", "equity", "commodity", "crypto", "gulf"] as const;
export type Kind = (typeof KINDS)[number];

/** `worldmonitor_kind`: the quotes that show. */
export const KIND_PARAM = parseAsStringLiteral(KINDS).withDefault("all");

export const SORTS = ["listed", "gains", "falls"] as const;
export type Sort = (typeof SORTS)[number];

/** `worldmonitor_sort`: the order they show in. */
export const SORT_PARAM = parseAsStringLiteral(SORTS).withDefault("listed");
