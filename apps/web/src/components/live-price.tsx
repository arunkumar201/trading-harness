import { useEffect, useRef } from "react";

import type { Quote } from "@/api/types";
import { formatDate, formatPercent, formatPrice, formatSignedPrice, toneClass } from "@/lib/format";
import { cn } from "@/lib/utils";
import { selectChange, selectChangePct, selectLast, useQuoteValue } from "@/live/hooks";

interface LiveProps {
  symbol: string;
  className?: string;
}

const FLASH = { duration: 450, easing: "ease-out" } as const;

/** The latest price. Tints for a moment in the direction it moved. */
export function LivePrice({ symbol, className }: LiveProps) {
  const last = useQuoteValue(symbol, selectLast);
  const element = useRef<HTMLSpanElement>(null);
  const previous = useRef<{ symbol: string; last: number | null }>({ symbol, last });

  useEffect(() => {
    const before = previous.current;
    previous.current = { symbol, last };
    if (before.symbol !== symbol || before.last === null || last === null) return;
    if (before.last === last) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const tone = last > before.last ? "var(--up)" : "var(--down)";
    element.current?.animate?.(
      [
        { backgroundColor: `color-mix(in srgb, ${tone} 30%, transparent)` },
        { backgroundColor: "transparent" },
      ],
      FLASH,
    );
  }, [symbol, last]);

  return (
    <span ref={element} className={cn("-mx-0.5 rounded-xs px-0.5", className)}>
      {formatPrice(last)}
    </span>
  );
}

export function LiveChangePct({ symbol, className }: LiveProps) {
  const change = useQuoteValue(symbol, selectChangePct);
  return <span className={cn(toneClass(change), className)}>{formatPercent(change)}</span>;
}

export function LiveChange({ symbol, className }: LiveProps) {
  const change = useQuoteValue(symbol, selectChange);
  return <span className={cn(toneClass(change), className)}>{formatSignedPrice(change)}</span>;
}

const selectCloseTime = (quote: Quote | undefined): number | null =>
  quote?.is_close ? quote.time : null;

/** Says so when the price shown is an old close, so it can't pass for the current price. */
export function CloseNote({ symbol, className }: LiveProps) {
  const time = useQuoteValue(symbol, selectCloseTime);
  if (time === null) return null;
  return (
    <span className={cn("text-xs text-muted-foreground", className)}>
      Close of {formatDate(time)}
    </span>
  );
}
