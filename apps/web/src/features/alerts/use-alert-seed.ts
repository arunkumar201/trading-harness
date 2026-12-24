import { useIntents } from "@/workspace/preferences";

/**
 * What the search box asked to put in the form for a new alert on `symbol`, and a key that changes
 * with it. Null when nobody asked, or asked for another stock.
 */
export function useAlertSeed(symbol: string) {
  const asked = useIntents((state) => state.alertDraft);
  const mine = asked?.symbol === symbol ? asked : null;
  const choice = mine?.side === "below" ? "price_below" : "price_above";
  return {
    seed: mine && ({ choice, level: mine.level } as const),
    key: `${symbol} ${mine?.id ?? ""}`,
  };
}
