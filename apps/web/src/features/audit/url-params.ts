import { parseAsBoolean, parseAsStringLiteral } from "nuqs";

import { type Group, GROUPS } from "./action-words";

const isGroup = (value: string): value is Group => Object.hasOwn(GROUPS, value);

export const GROUP_PARAM = parseAsStringLiteral(Object.keys(GROUPS).filter(isGroup)).withDefault(
  "all",
);
/** The names that the log itself uses, for whoever has to match it with the server's own logs. */
export const DETAILS_PARAM = parseAsBoolean.withDefault(false);
