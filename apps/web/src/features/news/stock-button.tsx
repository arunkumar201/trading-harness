import { SymbolName } from "@/components/symbol-name";
import { usePreferences } from "@/workspace/preferences";

/** A stock in a row of news. Pressing it selects that stock for the whole workspace. */
export function StockButton({ symbol }: { symbol: string }) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  return (
    <button
      type="button"
      title="Open on the chart"
      onClick={() => setSymbol(symbol)}
      className="rounded-xs font-medium underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
    >
      <SymbolName symbol={symbol} />
    </button>
  );
}
