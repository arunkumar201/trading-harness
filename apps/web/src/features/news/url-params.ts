import { createParser, parseAsStringLiteral } from "nuqs";

import type { WorldEvent } from "@/api/types";

import { CATEGORY_LABELS } from "./event-text";

export const NEWS_VIEWS = ["headlines", "impacts", "announcements"] as const;
export type NewsView = (typeof NEWS_VIEWS)[number];

type Category = WorldEvent["category"];

export const isCategory = (value: string): value is Category =>
  Object.hasOwn(CATEGORY_LABELS, value);

/** A tab inside the panel, so Back returns to the one before it. The filters replace. */
export const VIEW_PARAM = parseAsStringLiteral(NEWS_VIEWS)
  .withDefault("headlines")
  .withOptions({ history: "push" });

/** Missing means all of them. */
export const CATEGORY_PARAM = createParser<Category>({
  parse: (value) => (isCategory(value) ? value : null),
  serialize: String,
});

export const STOCKS_PARAM = parseAsStringLiteral(["all", "one"]).withDefault("all");
