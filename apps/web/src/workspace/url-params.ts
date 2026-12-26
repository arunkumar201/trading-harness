import { createParser, parseAsStringLiteral } from "nuqs";

import { cleanName } from "@/api/layout";
import { TIMEFRAMES } from "@/api/types";
import { COUNTRIES, toKey } from "@/lib/instrument";

import { DOCK_TABS, FIXED_PANELS, LEFT_TABS, OLD_PANELS, RIGHT_TABS } from "./preferences";
import { SECTIONS } from "./sections";

/** The backend's rule for a ticker, and the exchange in front as `lib/instrument.ts` writes it. */
const SYMBOL = /^((BSE|NYSE|NASDAQ):)?[A-Z0-9&._-]{1,32}$/;
const RUN_ID = /^[A-Za-z0-9_-]{1,64}$/;

/** Only the shape. Whether the market has the stock is known once its list has loaded. */
const parseAsSymbol = createParser({
  parse: (text) => {
    const key = toKey(text);
    return SYMBOL.test(key) ? key : null;
  },
  serialize: String,
});

const parseAsRunId = createParser({
  parse: (text) => (RUN_ID.test(text) ? text : null),
  serialize: String,
});

/** Hidden sections, as in `movers,ai`. Kept as one text in a fixed order, so that equal is equal. */
const parseAsSections = createParser({
  parse: (text) => {
    const asked = text.split(",");
    return SECTIONS.filter((id) => asked.includes(id)).join(",") || null;
  },
  serialize: String,
});

/** The name of a watchlist. Only its owner has one of that name, so to anyone else it says nothing. */
const parseAsListName = createParser({
  parse: (text) => (text && cleanName(text) === text ? text : null),
  serialize: String,
});

/**
 * The view, as the address keeps it. Anyone can write or read an address, so each value is checked
 * here, a wrong one counts as missing, and nothing secret, half typed or about money goes in.
 */
export const VIEW_PARAMS = {
  symbol: parseAsSymbol,
  /** The country of the share on screen. Left out for India, so that nothing changes with it alone. */
  market: parseAsStringLiteral(COUNTRIES),
  interval: parseAsStringLiteral(TIMEFRAMES),
  left: parseAsStringLiteral(LEFT_TABS),
  // Links from before the AI view and the views of Positions name a tab that has moved.
  dock: parseAsStringLiteral([...DOCK_TABS, ...OLD_PANELS, "predictions"]),
  right: parseAsStringLiteral(RIGHT_TABS),
  hide: parseAsSections,
  list: parseAsListName,
  backtest: parseAsRunId,
  research: parseAsRunId,
};

/** The one panel that a narrow window shows. A wide window has `left`, `dock` and `right` instead. */
export const PANEL_PARAM = parseAsStringLiteral([
  ...FIXED_PANELS,
  ...LEFT_TABS,
  ...DOCK_TABS,
  ...RIGHT_TABS,
  ...OLD_PANELS,
]);
