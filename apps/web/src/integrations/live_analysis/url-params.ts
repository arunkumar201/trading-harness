import { createParser, parseAsBoolean, parseAsStringLiteral, useQueryStates } from "nuqs";

import { PATTERN_WAYS, SCAN_SORTS, TRENDS } from "@/api/http/analysis-shapes";

/** The backend refuses a longer one. */
export const LONGEST_TEXT = 80;
const textUpTo = createParser({
  parse: (value: string) => (value.length <= LONGEST_TEXT ? value : null),
  serialize: String,
});

export const VIEWS = ["scan", "stock"] as const;

/** Filters, order and tab live in the address, so a link shows the same list. */
export const useScanParams = () =>
  useQueryStates(
    {
      view: parseAsStringLiteral(VIEWS).withDefault("scan").withOptions({ history: "push" }),
      text: textUpTo.withDefault(""),
      sector: textUpTo,
      trend: parseAsStringLiteral(TRENDS),
      pattern: parseAsStringLiteral(PATTERN_WAYS),
      sort: parseAsStringLiteral(SCAN_SORTS).withDefault("score"),
      descending: parseAsBoolean.withDefault(true),
    },
    {
      urlKeys: {
        view: "live_analysis_view",
        text: "live_analysis_text",
        sector: "live_analysis_sector",
        trend: "live_analysis_trend",
        pattern: "live_analysis_pattern",
        sort: "live_analysis_sort",
        descending: "live_analysis_down",
      },
    },
  );
