import {
  createParser,
  parseAsArrayOf,
  parseAsStringLiteral,
  useQueryStates,
  type inferParserType,
} from "nuqs";
import { useCallback, useMemo } from "react";

import { EXCHANGES } from "@/lib/instrument";

import { NO_FILTERS, PRESETS, SORT_KEYS, togglePreset, type Filters, type Sort } from "./screen";

export const LONGEST_TEXT = 80;
const LONGEST_SECTOR = 80;
const ALL = "all";
const DEFAULT_SORT: Sort = { key: "change_pct", descending: true };

const textUpTo = (longest: number) =>
  createParser({
    parse: (value) => (value.length <= longest ? value : null),
    serialize: String,
  });

/** "volume" has the largest first and "-volume" the smallest, and the same for every column. */
const parseAsSort = createParser<Sort>({
  parse: (value) => {
    const descending = !value.startsWith("-");
    const key = SORT_KEYS.find((item) => item === (descending ? value : value.slice(1)));
    return key ? { key, descending } : null;
  },
  serialize: ({ key, descending }) => (descending ? key : `-${key}`),
  eq: (a, b) => a.key === b.key && a.descending === b.descending,
});

const PARAMS = {
  screen_exchange: parseAsStringLiteral([...EXCHANGES, ALL]).withDefault(
    NO_FILTERS.exchange ?? ALL,
  ),
  screen_text: textUpTo(LONGEST_TEXT).withDefault(NO_FILTERS.text),
  screen_sector: textUpTo(LONGEST_SECTOR),
  screen_presets: parseAsArrayOf(parseAsStringLiteral(PRESETS.map(({ id }) => id))).withDefault([]),
  screen_sort: parseAsSort.withDefault(DEFAULT_SORT),
};

const toFilters = (url: inferParserType<typeof PARAMS>): Filters => ({
  exchange: url.screen_exchange === ALL ? null : url.screen_exchange,
  text: url.screen_text,
  sector: url.screen_sector,
  // An address can name one twice, or two that shut each other out. The buttons never do.
  presets: [...new Set(url.screen_presets)].reduce(togglePreset, []),
});

/** The screener's filters and order. They live in the address, so a link shows the same list. */
export function useScreen() {
  const [url, setUrl] = useQueryStates(PARAMS);
  const filters = useMemo(() => toFilters(url), [url]);
  const change = useCallback(
    (next: Filters, sort?: Sort) =>
      void setUrl({
        screen_exchange: next.exchange ?? ALL,
        screen_text: next.text,
        screen_sector: next.sector,
        screen_presets: [...next.presets],
        ...(sort && { screen_sort: sort }),
      }),
    [setUrl],
  );
  const setSort = useCallback((sort: Sort) => void setUrl({ screen_sort: sort }), [setUrl]);
  return { filters, sort: url.screen_sort, change, setSort };
}
