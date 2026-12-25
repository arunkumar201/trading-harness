import { ArrowDownIcon, ArrowUpIcon } from "lucide-react";
import { useEffect, type ReactNode } from "react";

import type { ScanRow, ScanSort } from "@/api/http/analysis-shapes";
import { SpacerRow } from "@/components/spacer-row";
import { SymbolName } from "@/components/symbol-name";
import { useRowWindow } from "@/components/use-row-window";
import { SIGNAL_WORDS, TREND_WORDS } from "@/features/predictions/words";
import { formatPercent, formatPrice, formatQuantity, toneClass } from "@/lib/format";
import { toKey } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { useRowHeight } from "@/workspace/density";
import { usePreferences } from "@/workspace/preferences";

interface Column {
  label: string;
  /** What the backend can sort by. */
  sort?: ScanSort;
  className: string;
  cell: (row: ScanRow) => ReactNode;
}

const COLUMNS: readonly Column[] = [
  { label: "Score", sort: "score", className: "num", cell: ({ score }) => score },
  {
    label: "Reading",
    className: "hidden @sm:table-cell",
    cell: ({ signal }) => SIGNAL_WORDS[signal],
  },
  { label: "Trend", className: "hidden @xl:table-cell", cell: ({ trend }) => TREND_WORDS[trend] },
  { label: "Price", className: "num", cell: ({ price }) => formatPrice(price) },
  {
    label: "Chg %",
    sort: "change_pct",
    className: "num",
    cell: ({ change_pct }) => (
      <span className={toneClass(change_pct)}>{formatPercent(change_pct)}</span>
    ),
  },
  {
    label: "RSI",
    sort: "rsi",
    className: "num hidden @lg:table-cell",
    cell: ({ rsi }) => formatQuantity(rsi),
  },
  {
    label: "Volume, × usual",
    sort: "volume_ratio",
    className: "num hidden @3xl:table-cell",
    cell: ({ volume_ratio }) => (volume_ratio === null ? "–" : formatPrice(volume_ratio)),
  },
  {
    label: "Newest pattern",
    className: "hidden @3xl:table-cell",
    cell: ({ pattern, pattern_direction }) =>
      pattern ? `${pattern}, ${pattern_direction ?? ""}` : "–",
  },
  { label: "Sector", className: "hidden @4xl:table-cell", cell: ({ sector }) => sector || "–" },
];

interface Props {
  rows: readonly ScanRow[];
  total: number;
  sort: ScanSort;
  descending: boolean;
  onSort: (sort: ScanSort, descending: boolean) => void;
  /** The last rows are in view. */
  onEnd: () => void;
}

/** How near the end, in rows, the next page is asked for. */
const AHEAD = 20;

export function ScanTable({ rows, total, sort, descending, onSort, onEnd }: Props) {
  const selected = usePreferences((state) => state.symbol);
  const setSymbol = usePreferences((state) => state.setSymbol);
  const rowHeight = useRowHeight();
  const { scroller, indexes, before, after, measure } = useRowWindow(
    rows.length,
    rowHeight,
    (index) => rows[index]?.instrument ?? index,
  );
  useEffect(() => {
    scroller.current?.scrollTo?.({ top: 0 });
    // oxlint-disable-next-line react/exhaustive-effect-dependencies - a new order starts at the top
  }, [scroller, sort, descending]);
  const more = rows.length < total;
  return (
    <div
      ref={scroller}
      className="min-h-0 flex-1 overflow-auto"
      onScroll={({ currentTarget: { scrollTop, clientHeight, scrollHeight } }) => {
        if (scrollTop + clientHeight > scrollHeight - AHEAD * rowHeight) onEnd();
      }}
    >
      <table className="data-table" aria-label="Technical scan" aria-rowcount={total + 1}>
        <thead>
          <tr aria-rowindex={1}>
            <Head label="Symbol" id="symbol" {...{ sort, descending, onSort }} />
            {COLUMNS.map(({ label, sort: id, className }) => (
              <Head key={label} {...{ label, id, className, sort, descending, onSort }} />
            ))}
          </tr>
        </thead>
        <tbody>
          <SpacerRow height={before} />
          {indexes.map((index) => {
            const row = rows[index];
            if (!row) return null;
            const symbol = toKey(row.instrument);
            return (
              <tr
                key={row.instrument}
                ref={measure}
                data-index={index}
                aria-rowindex={index + 2}
                className={cn("relative z-0", symbol === selected && "bg-accent")}
              >
                <td>
                  {/* The button covers the whole row, so a click anywhere selects the stock. */}
                  <button
                    type="button"
                    title={row.name}
                    aria-current={symbol === selected || undefined}
                    onClick={() => setSymbol(symbol)}
                    className="font-semibold outline-none after:absolute after:inset-0 focus-visible:after:inset-ring-2 focus-visible:after:inset-ring-ring"
                  >
                    <SymbolName symbol={symbol} />
                  </button>
                </td>
                {COLUMNS.map(({ label, className, cell }) => (
                  <td key={label} className={className}>
                    {cell(row)}
                  </td>
                ))}
              </tr>
            );
          })}
          <SpacerRow height={after} />
        </tbody>
      </table>
      {more && (
        <button
          type="button"
          onClick={onEnd}
          className="w-full px-3 py-1.5 text-left text-xs underline-offset-4 outline-none hover:underline focus-visible:inset-ring-2 focus-visible:inset-ring-ring"
        >
          Show more stocks
        </button>
      )}
    </div>
  );
}

function Head({
  label,
  id,
  className,
  sort,
  descending,
  onSort,
}: Pick<Props, "sort" | "descending" | "onSort"> & {
  label: string;
  id?: ScanSort | undefined;
  className?: string | undefined;
}) {
  if (!id) {
    return (
      <th scope="col" className={className}>
        {label}
      </th>
    );
  }
  const active = sort === id;
  const Icon = descending ? ArrowDownIcon : ArrowUpIcon;
  return (
    <th
      scope="col"
      aria-sort={active ? (descending ? "descending" : "ascending") : undefined}
      className={className}
    >
      <button
        type="button"
        // Numbers are read from the top down, names from A to Z.
        onClick={() => onSort(id, active ? !descending : id !== "symbol")}
        className={cn(
          "inline-flex items-center gap-0.5 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring",
          active && "font-semibold text-foreground",
        )}
      >
        {active && <Icon aria-hidden className="size-3" />}
        {label}
      </button>
    </th>
  );
}
