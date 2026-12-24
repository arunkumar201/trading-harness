import { parseAsStringLiteral } from "nuqs";

/** Which half of the page shows. */
export const VIEW_PARAM = parseAsStringLiteral(["usage", "plans"]).withDefault("usage");
/** The plan that the page asks about. Opening such a link only shows the question. */
export const CHOOSE_PARAM = parseAsStringLiteral(["team", "business"]);
