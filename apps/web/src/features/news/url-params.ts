import { createParser, parseAsStringLiteral } from "nuqs";

import type { WorldEvent } from "@/api/types";

import { CATEGORY_LABELS, SEVERITY_LABELS } from "./event-text";

export const NEWS_VIEWS = ["headlines", "impacts", "announcements"] as const;
export type NewsView = (typeof NEWS_VIEWS)[number];

type Category = WorldEvent["category"];

const isCategory = (value: string): value is Category => Object.hasOwn(CATEGORY_LABELS, value);

const isSeverity = (value: string): value is Severity => Object.hasOwn(SEVERITY_LABELS, value);

/** A tab inside the panel, so Back returns to the one before it. The filters replace. */
export const VIEW_PARAM = parseAsStringLiteral(NEWS_VIEWS)
  .withDefault("headlines")
  .withOptions({ history: "push" });

/** Missing means all of them. */
export const CATEGORY_PARAM = createParser<Category>({
  parse: (value) => (isCategory(value) ? value : null),
  serialize: String,
});

type Severity = WorldEvent["severity"];

export const SEVERITY_PARAM = createParser<Severity>({
  parse: (value) => (isSeverity(value) ? value : null),
  serialize: String,
});

export const STOCKS_PARAM = parseAsStringLiteral(["all", "one"]).withDefault("all");
