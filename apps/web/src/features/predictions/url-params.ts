import { parseAsBoolean, parseAsNumberLiteral, parseAsStringLiteral, useQueryState } from "nuqs";

export const VIEWS = ["stock", "rankings"] as const;
/** The horizons that the backend's models have, in sessions. */
export const HORIZONS = [5, 20] as const;

/** A place to go back to. The other two are settings, which replace the entry in the history. */
const VIEW_PARAM = parseAsStringLiteral(VIEWS)
  .withDefault("stock")
  .withOptions({ history: "push" });
const HORIZON_PARAM = parseAsNumberLiteral(HORIZONS).withDefault(5);
const EXPERIMENTAL_PARAM = parseAsBoolean.withDefault(false);

export const useView = () => useQueryState("ai", VIEW_PARAM);
export const useHorizon = () => useQueryState("ai_horizon", HORIZON_PARAM);
/** Whether models that are on trial, not in use or retired may show. Off unless the address says so. */
export const useExperimental = () => useQueryState("ai_experimental", EXPERIMENTAL_PARAM);
