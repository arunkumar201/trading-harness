import { createParser, parseAsArrayOf, parseAsStringLiteral } from "nuqs";

const ID = /^[A-Za-z0-9_-]{1,64}$/;
const parseAsId = createParser({
  parse: (text) => (ID.test(text) ? text : null),
  serialize: String,
});

/** `models_view`: which part of Admin > Models shows. */
export const MODEL_VIEWS = ["models", "experiments"] as const;
export const MODEL_VIEW_PARAM = parseAsStringLiteral(MODEL_VIEWS)
  .withDefault("models")
  .withOptions({ history: "push" });

/** `model`: the one whose test report is open. */
export const MODEL_PARAM = parseAsId.withOptions({ history: "push" });

/** `models_stage`: what the table is narrowed to. */
export const STAGE_FILTERS = ["all", "active", "shadow", "candidate", "retired"] as const;
export const STAGE_PARAM = parseAsStringLiteral(STAGE_FILTERS).withDefault("all");

/** `runs`: up to four runs that stand side by side. */
export const MOST_COMPARED = 4;
export const RUNS_PARAM = parseAsArrayOf(parseAsId).withDefault([]);

/** `runs_sort` */
export const RUN_SORTS = ["newest", "score", "return"] as const;
export const SORT_PARAM = parseAsStringLiteral(RUN_SORTS).withDefault("newest");
