import { createParser, parseAsBoolean, parseAsStringLiteral } from "nuqs";

import { type Group, GROUPS } from "./action-words";

const isGroup = (value: string): value is Group => Object.hasOwn(GROUPS, value);

export const GROUP_PARAM = parseAsStringLiteral(Object.keys(GROUPS).filter(isGroup)).withDefault(
  "all",
);
/** The names that the log itself uses, for whoever has to match it with the server's own logs. */
export const DETAILS_PARAM = parseAsBoolean.withDefault(false);

export const LONGEST_PERSON = 40;
const PERSON = createParser({
  parse: (value) => (value.length <= LONGEST_PERSON ? value : null),
  serialize: String,
}).withDefault("");
/**
 * A day that the backend takes, or nothing. While someone types a year, a date field already gives
 * days such as 0002-12-22.
 */
export const dayOf = (value: string): string =>
  /^20\d\d-\d\d-\d\d$/.test(value) && !Number.isNaN(Date.parse(value)) ? value : "";
const DAY = createParser({
  parse: (value) => dayOf(value) || null,
  serialize: String,
}).withDefault("");

export const SEARCH_PARAMS = { activity_person: PERSON, activity_from: DAY, activity_to: DAY };
