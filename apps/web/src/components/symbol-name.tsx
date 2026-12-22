import { exchangeOf, tickerOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";

/**
 * A ticker and the exchange it is listed on. The same company can be on NSE and on BSE, so use this
 * wherever a stock is named. In a sentence or a label use `labelOf`.
 */
export function SymbolName({ symbol, className }: { symbol: string; className?: string }) {
  return (
    <span className={cn("inline-flex max-w-full items-baseline gap-1", className)}>
      {/* A long ticker is cut before the exchange is. */}
      <span className="truncate">{tickerOf(symbol)}</span>{" "}
      <span className="shrink-0 text-2xs font-normal text-muted-foreground">
        {exchangeOf(symbol)}
      </span>
    </span>
  );
}
