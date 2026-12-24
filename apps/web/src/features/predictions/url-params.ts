import { useInstruments } from "@/api/queries";
import { parseAsBoolean, parseAsNumberLiteral, parseAsStringLiteral, useQueryState } from "nuqs";

export const VIEWS = ["stock", "rankings"] as const;
/** The horizons that the backend's models have, in sessions. */
export const HORIZONS = [1, 5, 10, 20] as const;

/** A place to go back to. The other two are settings, which replace the entry in the history. */
const VIEW_PARAM = parseAsStringLiteral(VIEWS)
  .withDefault("stock")
  .withOptions({ history: "push" });
const HORIZON_PARAM = parseAsNumberLiteral(HORIZONS).withDefault(5);

export const useView = () => useQueryState("ai", VIEW_PARAM);
export const useHorizon = () => useQueryState("ai_horizon", HORIZON_PARAM);
/**
 * Whether models that are on trial, not in use or retired may show. Off for real prices unless someone
 * asks. Sample prices only ever have models on trial and nothing real to lose, so there they show.
 */
export function useExperimental(): readonly [boolean, (next: boolean) => void] {
  const [asked, setAsked] = useQueryState("ai_experimental", parseAsBoolean);
  const usual = useInstruments().data?.meta.synthetic ?? false;
  // The usual choice need not stand in the address.
  return [asked ?? usual, (next) => void setAsked(next === usual ? null : next)];
}
