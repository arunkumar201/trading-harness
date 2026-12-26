import { useEffect, useRef } from "react";

import type { Quote } from "@/api/types";
import {
  formatSession,
  formatMoney,
  formatPercent,
  formatPriceIn,
  formatSignedPrice,
  toneOfText,
} from "@/lib/format";
import { currencyOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import {
  selectChange,
  selectChangePct,
  selectLast,
  useFeedStatus,
  useQuoteValue,
  useStaleAge,
} from "@/live/hooks";

import { SampleBadge } from "./sample-badge";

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
      {formatPriceIn(currencyOf(symbol), last)}
    </span>
  );
}

export function LiveChangePct({ symbol, className }: LiveProps) {
  const text = formatPercent(useQuoteValue(symbol, selectChangePct));
  return <span className={cn(toneOfText(text), className)}>{text}</span>;
}

export function LiveChange({ symbol, className }: LiveProps) {
  const change = useQuoteValue(symbol, selectChange);
  const currency = currencyOf(symbol);
  const text =
    currency === "INR"
      ? formatSignedPrice(change)
      : formatMoney(change, currency, { signed: true });
  return <span className={cn(toneOfText(text), className)}>{text}</span>;
}

const selectCloseTime = (quote: Quote | undefined): number | null =>
  quote?.is_close ? quote.time : null;

const selectSource = (quote: Quote | undefined) => quote?.source ?? null;

/**
 * Says so when the price shown is an old close, so it can't pass for the current price. A stored
 * real close also says where it is from; `brief` keeps that for the tooltip, where room is short.
 */
export function CloseNote({ symbol, className, brief = false }: LiveProps & { brief?: boolean }) {
  const time = useQuoteValue(symbol, selectCloseTime);
  const source = useQuoteValue(symbol, selectSource);
  if (time === null) return null;
  const short =
    source === null ? `Close of ${formatSession(time)}` : `End of day, ${formatSession(time)}`;
  const full = source === null ? short : `${short}, ${source}`;
  return (
    <span title={full} className={cn("text-xs text-muted-foreground", className)}>
      {brief ? short : full}
    </span>
  );
}

const selectQuality = (quote: Quote | undefined) => quote?.quality ?? null;

/**
 * Says in words when a price is old, odd or made up. Nothing for a price that is none of these.
 * Show it beside every live price, so a frozen number can't pass for a current one.
 */
export function PriceMarks({ symbol, className }: LiveProps) {
  const age = useStaleAge(symbol);
  const quality = useQuoteValue(symbol, selectQuality);
  // A feed that is made up as a whole has its badge on the panel already.
  const badged = useFeedStatus((status) => status.meta?.synthetic ?? false);
  const simulated = quality === "simulated" && !badged;
  if (age === null && quality !== "suspect" && !simulated) return null;
  return (
    <span className={cn("inline-flex shrink-0 gap-1 text-2xs whitespace-nowrap", className)}>
      {age !== null && (
        <span
          title="This price has not changed for this long. It may be old."
          className="rounded-sm bg-secondary px-1 font-semibold text-secondary-foreground"
        >
          Stale {age}
        </span>
      )}
      {quality === "suspect" && (
        <span
          title="This price looks odd. Check it before you rely on it."
          className="rounded-sm px-1 font-semibold text-destructive inset-ring inset-ring-destructive"
        >
          Suspect
        </span>
      )}
      {simulated && <SampleBadge label="Simulated" className="h-4" />}
    </span>
  );
}
