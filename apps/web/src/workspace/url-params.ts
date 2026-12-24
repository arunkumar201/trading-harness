import { createParser, parseAsStringLiteral } from "nuqs";

import { TIMEFRAMES } from "@/api/types";
import { toKey } from "@/lib/instrument";

import { DOCK_TABS, FIXED_PANELS, LEFT_TABS } from "./preferences";

/** The backend's rule for a ticker, and the exchange in front as `lib/instrument.ts` writes it. */
const SYMBOL = /^(BSE:)?[A-Z0-9&._-]{1,32}$/;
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

/**
 * The view, as the address keeps it. Anyone can write or read an address, so each value is checked
 * here, a wrong one counts as missing, and nothing secret, half typed or about money goes in.
 */
export const VIEW_PARAMS = {
  symbol: parseAsSymbol,
  interval: parseAsStringLiteral(TIMEFRAMES),
  left: parseAsStringLiteral(LEFT_TABS),
  dock: parseAsStringLiteral(DOCK_TABS),
  backtest: parseAsRunId,
  research: parseAsRunId,
};

/** The one panel that a narrow window shows. A wide window has `left` and `dock` instead. */
export const PANEL_PARAM = parseAsStringLiteral([...FIXED_PANELS, ...LEFT_TABS, ...DOCK_TABS]);
