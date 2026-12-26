import {
  createParser,
  parseAsArrayOf,
  parseAsStringLiteral,
  useQueryStates,
  type inferParserType,
} from "nuqs";
import { useCallback, useMemo } from "react";

import { useDisplay } from "@/lib/display";
import { INDIAN_EXCHANGES, type IndianExchange } from "@/lib/instrument";
import { parseAsSortBy } from "@/lib/sort-param";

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

const PARAMS = {
  // With none, the market that this person chose to open first.
  screen_exchange: parseAsStringLiteral([...INDIAN_EXCHANGES, ALL]),
  screen_text: textUpTo(LONGEST_TEXT).withDefault(NO_FILTERS.text),
  screen_sector: textUpTo(LONGEST_SECTOR),
  screen_presets: parseAsArrayOf(parseAsStringLiteral(PRESETS.map(({ id }) => id))).withDefault([]),
  screen_sort: parseAsSortBy(SORT_KEYS).withDefault(DEFAULT_SORT),
};

const toFilters = (url: inferParserType<typeof PARAMS>, first: IndianExchange): Filters => ({
  exchange: url.screen_exchange === ALL ? null : (url.screen_exchange ?? first),
  text: url.screen_text,
  sector: url.screen_sector,
  // An address can name one twice, or two that shut each other out. The buttons never do.
  presets: [...new Set(url.screen_presets)].reduce(togglePreset, []),
});

/** The screener's filters and order. They live in the address, so a link shows the same list. */
export function useScreen() {
  const [url, setUrl] = useQueryStates(PARAMS);
  const first = useDisplay((state) => state.market);
  const filters = useMemo(() => toFilters(url, first), [url, first]);
  const change = useCallback(
    (next: Filters, sort?: Sort) =>
      void setUrl({
        // A link to any other than the usual one says so.
        screen_exchange:
          next.exchange === first && first === NO_FILTERS.exchange ? null : (next.exchange ?? ALL),
        screen_text: next.text,
        screen_sector: next.sector,
        screen_presets: [...next.presets],
        ...(sort && { screen_sort: sort }),
      }),
    [setUrl, first],
  );
  const setSort = useCallback((sort: Sort) => void setUrl({ screen_sort: sort }), [setUrl]);
  return { filters, sort: url.screen_sort, change, setSort };
}
