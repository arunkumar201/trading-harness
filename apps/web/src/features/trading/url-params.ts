import { parseAsStringLiteral } from "nuqs";

import { parseAsSortBy, type SortBy } from "@/lib/sort-param";

export const PORTFOLIO_VIEWS = ["holdings", "performance", "limits"] as const;
export type PortfolioView = (typeof PORTFOLIO_VIEWS)[number];

/** A tab inside the Positions panel, so Back returns to the one before it. */
export const PORTFOLIO_PARAM = parseAsStringLiteral(PORTFOLIO_VIEWS)
  .withDefault("holdings")
  .withOptions({ history: "push" });

export const ORDER_FILTERS = ["all", "waiting", "done"] as const;
export type OrderFilter = (typeof ORDER_FILTERS)[number];

/** A filter replaces the entry in the history, as in the other panels. */
export const ORDERS_PARAM = parseAsStringLiteral(ORDER_FILTERS).withDefault("all");

export const HOLDING_KEYS = [
  "symbol",
  "quantity",
  "sellable",
  "average",
  "last",
  "day",
  "invested",
  "value",
  "pnl",
  "share",
] as const;
export type HoldingKey = (typeof HOLDING_KEYS)[number];
export type HoldingSort = SortBy<HoldingKey>;

/** Without one the shares stand as the account sends them. */
export const HOLDINGS_SORT_PARAM = parseAsSortBy(HOLDING_KEYS);
