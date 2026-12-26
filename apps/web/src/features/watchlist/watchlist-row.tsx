import { memo, type KeyboardEvent } from "react";

import { CloseNote, LiveChangePct, LivePrice, PriceMarks } from "@/components/live-price";
import { SymbolName } from "@/components/symbol-name";
import { useDisplay } from "@/lib/display";
import { cn } from "@/lib/utils";

import { RowMenu, type RowAction } from "./row-menu";

interface Props {
  symbol: string;
  name: string;
  selected: boolean;
  /** One row at a time can be reached with Tab. The arrow keys move between rows. */
  tabbable: boolean;
  onSelect: (symbol: string) => void;
  onFocus: (symbol: string) => void;
  onKeyDown: (event: KeyboardEvent, symbol: string) => void;
  onAction: (symbol: string, action: RowAction) => void;
}

/** Memoised, and takes no price as a prop: a tick redraws the price cells and never the row. */
export const WatchlistRow = memo(function WatchlistRow({
  symbol,
  name,
  selected,
  tabbable,
  onSelect,
  onFocus,
  onKeyDown,
  onAction,
}: Props) {
  useDisplay(); // drawn again when the person chooses another zone or number style
  return (
    <li
      className={cn(
        "relative flex items-center border-b hover:bg-accent",
        // The flashes of rows out of sight would cost as much as those on screen. Where rows are close
        // together their height is known without drawing them.
        "compact:[contain-intrinsic-height:auto_var(--row)] compact:[content-visibility:auto]",
        // It also clips what draws outside the row, such as the focus ring of its buttons.
        "compact:focus-within:[content-visibility:visible]",
        selected && "bg-accent",
      )}
    >
      {selected && (
        <span aria-hidden className="absolute inset-y-0 left-0 border-l-[3px] border-primary" />
      )}
      <button
        type="button"
        data-row={symbol}
        tabIndex={tabbable ? 0 : -1}
        aria-current={selected || undefined}
        aria-keyshortcuts="B S Delete Alt+ArrowUp Alt+ArrowDown"
        onClick={() => onSelect(symbol)}
        onFocus={() => onFocus(symbol)}
        onKeyDown={(event) => onKeyDown(event, symbol)}
        className="grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 py-1 pr-1 pl-3 text-left outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-ring compact:min-h-(--row) compact:grid-cols-[minmax(0,1fr)_auto_3.25rem] compact:py-0 compact:text-xs"
      >
        <SymbolName symbol={symbol} className="font-semibold" />
        <LivePrice symbol={symbol} className="text-right" />
        {/* Close together, the marks have a line of their own, and only while there are any. */}
        <span className="flex min-w-0 items-center gap-1.5 compact:col-span-3 compact:row-start-2">
          <span className="truncate text-xs text-muted-foreground compact:sr-only">{name}</span>
          <PriceMarks symbol={symbol} className="ml-auto" />
          <CloseNote symbol={symbol} brief className="ml-auto shrink-0" />
        </span>
        <LiveChangePct symbol={symbol} className="text-right text-xs" />
      </button>
      <RowMenu symbol={symbol} tabbable={tabbable} onAction={onAction} />
    </li>
  );
});
