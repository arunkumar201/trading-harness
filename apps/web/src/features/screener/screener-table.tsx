import { useVirtualizer } from "@tanstack/react-virtual";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { useColumns } from "@/components/column-picker";
import { SpacerRow } from "@/components/spacer-row";
import { cn } from "@/lib/utils";
import { useWatchSymbols } from "@/live/hooks";
import { useRowHeight } from "@/workspace/density";
import { usePreferences, watchedIn } from "@/workspace/preferences";

import { shownColumns } from "./columns";
import type { ScreenerItem, Sort } from "./screen";
import { ScreenerTableRow } from "./screener-row";
import { TableHeader } from "./table-header";
import { useDebounced } from "./use-debounced";

const HEADER_HEIGHT = 28;
const SETTLE_MS = 200;

interface Props {
  items: readonly ScreenerItem[];
  sort: Sort;
  /** Set when the list has more than one exchange. */
  showExchange: boolean;
  onSort: (sort: Sort) => void;
}

function toggleWatch(symbol: string): void {
  const { addToWatchlist, removeFromWatchlist } = usePreferences.getState();
  if (watchedIn(usePreferences.getState()).includes(symbol)) removeFromWatchlist(symbol);
  else addToWatchlist(symbol);
}

export function ScreenerTable({ items, sort, showExchange, onSort }: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const pendingFocus = useRef<string | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const selected = usePreferences((state) => state.symbol);
  const setSymbol = usePreferences((state) => state.setSymbol);
  const watchlist = usePreferences(watchedIn);
  const watched = useMemo(() => new Set(watchlist), [watchlist]);

  const chosen = useColumns("screener");
  const { columns, isChosen, minWidth } = useMemo(() => shownColumns(chosen), [chosen]);

  const rowHeight = useRowHeight();

  // Its functions go only to handlers and effects here, never to a memoised row.
  // oxlint-disable-next-line react/incompatible-library
  const virtualizer = useVirtualizer({
    count: items.length,
    getScrollElement: () => scroller.current,
    estimateSize: () => rowHeight,
    getItemKey: (index) => items[index]?.symbol ?? index,
    overscan: 8,
    // The header stays on top and covers this much of the list.
    scrollPaddingEnd: HEADER_HEIGHT,
  });
  // It keeps the heights that it knew. Ask again when the person chooses another density.
  useEffect(() => virtualizer.measure(), [virtualizer, rowHeight]);
  const rows = virtualizer.getVirtualItems();
  const visible = rows.flatMap(({ index }) => items[index]?.symbol ?? []);

  // While someone scrolls, the live stream keeps its symbols. It changes once they stop.
  const settled = useDebounced(visible.join(","), SETTLE_MS);
  useWatchSymbols(useMemo(() => (settled ? settled.split(",") : []), [settled]));

  // A new order or filter starts at the top. `items` only changes when one of them does.
  useEffect(() => {
    scroller.current?.scrollTo?.({ top: 0 });
  }, [items]);

  // The row to focus may be drawn only after the scroll, so look for it on every draw.
  useEffect(() => {
    if (pendingFocus.current === null) return;
    const buttons = scroller.current?.querySelectorAll<HTMLElement>("[data-symbol]") ?? [];
    const target = [...buttons].find(({ dataset }) => dataset.symbol === pendingFocus.current);
    if (!target) return;
    pendingFocus.current = null;
    target.focus({ preventScroll: true });
  });

  const onKeyDown = useCallback(
    (event: KeyboardEvent, index: number) => {
      const page = Math.max(1, Math.floor((scroller.current?.clientHeight ?? 0) / rowHeight) - 1);
      const last = items.length - 1;
      const targets: Record<string, number> = {
        ArrowUp: index - 1,
        ArrowDown: index + 1,
        PageUp: index - page,
        PageDown: index + page,
        Home: 0,
        End: last,
      };
      const wanted = targets[event.key];
      if (wanted === undefined || event.altKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      const next = Math.min(last, Math.max(0, wanted));
      virtualizer.scrollToIndex(next);
      // Already there. A focus left pending would be taken later, from whoever is typing.
      if (next === index) return;
      const symbol = items[next]?.symbol ?? null;
      pendingFocus.current = symbol;
      setFocused(symbol);
    },
    [items, rowHeight, virtualizer],
  );

  const tabbable =
    [focused, selected].find((symbol) => symbol !== null && visible.includes(symbol)) ?? visible[0];
  const before = rows[0]?.start ?? 0;
  const after = virtualizer.getTotalSize() - (rows.at(-1)?.end ?? 0);

  return (
    <div
      ref={scroller}
      className={cn(
        "min-h-0 flex-1 overflow-y-auto",
        isChosen ? "overflow-x-auto" : "overflow-x-hidden",
      )}
    >
      <table
        // Tighter in a narrow panel, so that symbols are not cut short.
        className="data-table table-fixed [&_td]:px-1.5 @sm:[&_td]:px-2.5 [&_th]:px-1.5 @sm:[&_th]:px-2.5"
        style={{ minWidth }}
        aria-label="Screener results"
        aria-rowcount={items.length + 1}
      >
        <TableHeader columns={columns} isChosen={isChosen} sort={sort} onSort={onSort} />
        <tbody>
          <SpacerRow height={before} />
          {rows.map(({ index, key }) => {
            const item = items[index];
            return (
              item && (
                <ScreenerTableRow
                  key={key}
                  item={item}
                  index={index}
                  columns={columns}
                  isChosen={isChosen}
                  sortedBy={sort.key}
                  showExchange={showExchange}
                  selected={item.symbol === selected}
                  watched={watched.has(item.symbol)}
                  tabbable={item.symbol === tabbable}
                  onSelect={setSymbol}
                  onFocus={setFocused}
                  onKeyDown={onKeyDown}
                  onToggleWatch={toggleWatch}
                />
              )
            );
          })}
          <SpacerRow height={after} />
        </tbody>
      </table>
    </div>
  );
}
