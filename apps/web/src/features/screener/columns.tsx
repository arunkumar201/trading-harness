import type { ReactNode } from "react";

import { LivePrice } from "@/components/live-price";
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
  /** The same width in rem, for the sum of the columns that someone chose. */
  rem: number;
  /** Text stands on the left. Numbers don't. */
  isText?: true;
  /** From which panel width the column shows. The sorted column always shows, too. */
  from: string;
  cell: (item: ScreenerItem) => ReactNode;
}

/** Real prices come without a delivery share until someone loads it. */
const Unknown = () => <span className="text-muted-foreground">No data</span>;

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
    width: "w-[4.5rem]",
    rem: 4.5,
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
    title: "Change at the last close in percent",
    width: "w-16",
    rem: 4,
    from: "",
    // Not the live one: the filters and the order go by this, and the two must agree.
    cell: ({ change_pct }) => (
      <span className={toneClass(change_pct)}>{formatPercent(change_pct)}</span>
    ),
  },
  {
    key: "volume",
    label: "Volume",
    width: "w-[4.5rem]",
    rem: 4.5,
    from: "hidden @sm:table-cell",
    cell: ({ volume }) => formatCompact(volume),
  },
  {
    key: "volume_ratio",
    label: "Vol x",
    title: "Volume against the average of the 20 sessions before",
    width: "w-16",
    rem: 4,
    from: "hidden @xl:table-cell",
    cell: ({ volume_ratio }) => (volume_ratio === null ? "–" : `${formatPrice(volume_ratio)}x`),
  },
  {
    key: "rsi_14",
    label: "RSI",
    title: "RSI over 14 days",
    width: "w-12",
    rem: 3,
    from: "hidden @md:table-cell",
    cell: ({ rsi_14 }) => formatQuantity(rsi_14),
  },
  {
    key: "vs_sma_50",
    label: "vs SMA 50",
    title: "Distance from the 50 day average in percent",
    width: "w-[5.75rem]",
    rem: 5.75,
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
    rem: 7.25,
    from: "hidden @2xl:table-cell",
    cell: ({ below_high }) => formatPercent(below_high, { signed: false }),
  },
  {
    key: "delivery_pct",
    label: "Delivery",
    title: "Share of the traded shares that were delivered, in percent",
    width: "w-20",
    rem: 5,
    from: "hidden @3xl:table-cell",
    cell: ({ delivery_pct }) =>
      delivery_pct === null ? <Unknown /> : formatPercent(delivery_pct, { signed: false }),
  },
  // These show for whoever chooses them.
  {
    key: "sma_50",
    label: "SMA 50",
    title: "Average close of 50 days",
    width: "w-[4.75rem]",
    rem: 4.75,
    from: "hidden",
    cell: ({ sma_50 }) => formatPrice(sma_50),
  },
  {
    key: "high_52w",
    label: "52w high",
    title: "Highest price in 52 weeks",
    width: "w-[5.25rem]",
    rem: 5.25,
    from: "hidden",
    cell: ({ high_52w }) => formatPrice(high_52w),
  },
  {
    key: "low_52w",
    label: "52w low",
    title: "Lowest price in 52 weeks",
    width: "w-[5.25rem]",
    rem: 5.25,
    from: "hidden",
    cell: ({ low_52w }) => formatPrice(low_52w),
  },
  {
    key: "sector",
    label: "Sector",
    width: "w-28",
    rem: 7,
    isText: true,
    from: "hidden",
    cell: ({ sector }) => <span className="block truncate">{sector}</span>,
  },
];

/**
 * Narrow panels show the symbol, two numbers and whatever the table is sorted by. When that is a
 * column that would be hidden, the last price gives up its place in the narrowest ones. Columns that
 * someone chose all show, and the table scrolls sideways where they don't fit.
 */
export function columnClass(column: Column, sortedBy: SortKey, isChosen: boolean): string {
  const base = cn(!column.isText && "num", column.width);
  const sortedIsExtra = COLUMNS.some(({ key, from }) => key === sortedBy && from !== "");
  if (isChosen || column.key === sortedBy) return base;
  if (column.key === "last" && sortedIsExtra) return cn(base, "hidden @sm:table-cell");
  return cn(base, column.from);
}

const SYMBOL_AND_BUTTON_REM = 9;

/** The columns to draw, and how wide the table has to be for them. Null shows as many as fit. */
export function shownColumns(chosen: readonly string[] | null) {
  if (!chosen) return { columns: COLUMNS, isChosen: false, minWidth: undefined };
  const columns = COLUMNS.filter(({ key }) => chosen.includes(key));
  const rem = columns.reduce((sum, column) => sum + column.rem, SYMBOL_AND_BUTTON_REM);
  return { columns, isChosen: true, minWidth: `${rem}rem` };
}
