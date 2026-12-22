import type { ReactNode } from "react";

import { LiveChangePct, LivePrice } from "@/components/live-price";
import { formatCompact, formatPercent, formatPrice, formatQuantity, toneClass } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useQuoteValue } from "@/live/hooks";

import type { ScreenerItem, SortKey } from "./screen";

export interface Column {
  key: Exclude<SortKey, "symbol">;
  label: string;
  /** The full name, where the label is short. */
  title?: string;
  width: string;
  /** From which panel width the column shows. The sorted column always shows. */
  from: string;
  cell: (item: ScreenerItem) => ReactNode;
}

const hasQuote = (quote: unknown): number => (quote ? 1 : 0);

/** The live value once there is one, and the snapshot's until then. */
function LiveOr({
  symbol,
  live,
  children,
}: {
  symbol: string;
  live: ReactNode;
  children: ReactNode;
}) {
  return useQuoteValue(symbol, hasQuote) ? live : children;
}

export const COLUMNS: readonly Column[] = [
  {
    key: "last",
    label: "Last",
    width: "w-20",
    from: "",
    cell: ({ symbol, last }) => (
      <LiveOr symbol={symbol} live={<LivePrice symbol={symbol} />}>
        {formatPrice(last)}
      </LiveOr>
    ),
  },
  {
    key: "change_pct",
    label: "Chg %",
    title: "Change today in percent",
    width: "w-[4.25rem]",
    from: "",
    cell: ({ symbol, change_pct }) => (
      <LiveOr symbol={symbol} live={<LiveChangePct symbol={symbol} />}>
        <span className={toneClass(change_pct)}>{formatPercent(change_pct)}</span>
      </LiveOr>
    ),
  },
  {
    key: "volume",
    label: "Volume",
    width: "w-[4.5rem]",
    from: "hidden @sm:table-cell",
    cell: ({ volume }) => formatCompact(volume),
  },
  {
    key: "rsi_14",
    label: "RSI",
    title: "RSI over 14 days",
    width: "w-12",
    from: "hidden @md:table-cell",
    cell: ({ rsi_14 }) => formatQuantity(rsi_14),
  },
  {
    key: "vs_sma_50",
    label: "vs SMA 50",
    title: "Distance from the 50 day average in percent",
    width: "w-[5.75rem]",
    from: "hidden @lg:table-cell",
    cell: ({ vs_sma_50 }) => (
      <span className={toneClass(vs_sma_50)}>{formatPercent(vs_sma_50)}</span>
    ),
  },
  {
    key: "below_high",
    label: "Below 52w high",
    title: "How far the price is below its highest in 52 weeks, in percent",
    width: "w-[7.25rem]",
    from: "hidden @2xl:table-cell",
    cell: ({ below_high }) => formatPercent(below_high, { signed: false }),
  },
];

/**
 * Narrow panels show the symbol, two numbers and whatever the table is sorted by. When that is a
 * column that would be hidden, the last price gives up its place in the narrowest ones.
 */
export function columnClass(column: Column, sortedBy: SortKey): string {
  const sortedIsExtra = COLUMNS.some(({ key, from }) => key === sortedBy && from !== "");
  if (column.key === sortedBy) return cn("num", column.width);
  if (column.key === "last" && sortedIsExtra) {
    return cn("num hidden @sm:table-cell", column.width);
  }
  return cn("num", column.width, column.from);
}
