import { createParser, parseAsStringLiteral } from "nuqs";

import type { WorldEvent } from "@/api/types";

import { CATEGORY_LABELS, SEVERITY_LABELS } from "./event-text";

export const NEWS_VIEWS = ["all", "headlines", "impacts", "announcements"] as const;
export type NewsView = (typeof NEWS_VIEWS)[number];

/** Every stock, those of the watchlist, the one on the chart, or a sector as "sector:Banks". */
export type StockFilter = "all" | "watchlist" | "one" | `sector:${string}`;

const SECTOR = "sector:";
/** As in the backend, which refuses a longer one. */
const MAX_SECTOR = 80;

export const sectorOf = (stocks: StockFilter): string | null =>
  stocks.startsWith(SECTOR) ? stocks.slice(SECTOR.length) : null;

export const isStockFilter = (value: unknown): value is StockFilter =>
  value === "all" ||
  value === "watchlist" ||
  value === "one" ||
  (typeof value === "string" &&
    value.startsWith(SECTOR) &&
    value.length > SECTOR.length &&
    value.length <= SECTOR.length + MAX_SECTOR);

export type Category = WorldEvent["category"];
export type Severity = WorldEvent["severity"];

export const isCategory = (value: string): value is Category =>
  Object.hasOwn(CATEGORY_LABELS, value);

export const isSeverity = (value: string): value is Severity =>
  Object.hasOwn(SEVERITY_LABELS, value);

/** A tab inside the panel, so Back returns to the one before it. The filters replace. */
export const VIEW_PARAM = parseAsStringLiteral(NEWS_VIEWS)
  .withDefault("all")
  .withOptions({ history: "push" });

/** Missing means all of them. */
export const CATEGORY_PARAM = createParser<Category>({
  parse: (value) => (isCategory(value) ? value : null),
  serialize: String,
});

/** Missing means any. */
export const SEVERITY_PARAM = createParser<Severity>({
  parse: (value) => (isSeverity(value) ? value : null),
  serialize: String,
});

/** Two capital letters. Missing means the whole world. */
export const COUNTRY_PARAM = createParser<string>({
  parse: (value) => (/^[A-Z]{2}$/.test(value) ? value : null),
  serialize: String,
});

/** Missing means what this browser remembers: see `useStockFilter`. */
export const STOCKS_PARAM = createParser<StockFilter>({
  parse: (value) => (isStockFilter(value) ? value : null),
  serialize: String,
});
