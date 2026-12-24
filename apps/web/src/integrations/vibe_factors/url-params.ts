import { createParser, parseAsInteger, parseAsString } from "nuqs";

const matching = (pattern: RegExp) =>
  createParser({
    parse: (text) => (pattern.test(text) ? text : null),
    serialize: String,
  });

/** What the form holds, and `vibe_factors_run`: the test that is open. */
export const PARAMS = {
  vibe_factors_factor: matching(/^[a-z0-9_]{2,40}$/).withDefault("roc20"),
  vibe_factors_horizon: parseAsInteger.withDefault(5),
  /** Empty is every stock. */
  vibe_factors_sector: parseAsString.withDefault(""),
  vibe_factors_years: parseAsInteger.withDefault(3),
  vibe_factors_run: matching(/^[a-f0-9]{32}$/).withOptions({ history: "push" }),
};
