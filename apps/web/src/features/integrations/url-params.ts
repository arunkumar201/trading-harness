import { createParser, parseAsString, parseAsStringLiteral } from "nuqs";

const ID = /^[a-z0-9_]{1,64}$/;
const parseAsId = createParser({
  parse: (text) => (ID.test(text) ? text : null),
  serialize: String,
});

/** `admin_view`: what the Admin panel shows. */
export const ADMIN_VIEWS = ["people", "integrations", "models", "ai", "health"] as const;
export type AdminView = (typeof ADMIN_VIEWS)[number];
export const ADMIN_VIEW_PARAM = parseAsStringLiteral(ADMIN_VIEWS)
  .withDefault("people")
  .withOptions({ history: "push" });

/** `integration`: the one whose drawer is open in the Admin panel. */
export const INTEGRATION_PARAM = parseAsId.withOptions({ history: "push" });

/** `integration_search`: what the table is narrowed to. */
export const SEARCH_PARAM = parseAsString.withDefault("");

/** `integration_panel`: the one that the Integrations panel shows. */
export const PANEL_PARAM = parseAsId.withOptions({ history: "push" });
