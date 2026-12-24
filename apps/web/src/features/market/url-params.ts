import { parseAsStringLiteral, useQueryState } from "nuqs";

export const MARKET_VIEWS = ["movers", "sectors"] as const;

const VIEW_PARAM = parseAsStringLiteral(MARKET_VIEWS).withDefault("movers");

/** The list that the Movers panel shows. */
export const useMarketView = () => useQueryState("movers", VIEW_PARAM);
