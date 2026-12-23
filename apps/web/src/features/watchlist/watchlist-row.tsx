import { memo, type KeyboardEvent } from "react";

import { CloseNote, LiveChangePct, LivePrice, PriceMarks } from "@/components/live-price";
import { SymbolName } from "@/components/symbol-name";
import { cn } from "@/lib/utils";

import { RowMenu, type RowAction } from "./row-menu";

interface Props {
  symbol: string;
  name: string;
  selected: boolean;
  /** One row at a time can be reached with Tab. The arrow keys move between rows. */
  tabbable: boolean;
  canTrade: boolean;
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
  canTrade,
  onSelect,
  onFocus,
  onKeyDown,
  onAction,
}: Props) {
  return (
    <li
      className={cn("relative flex items-center border-b hover:bg-accent", selected && "bg-accent")}
    >
      {selected && (
        <span aria-hidden className="absolute inset-y-0 left-0 border-l-[3px] border-primary" />
      )}
      <button
        type="button"
        data-row={symbol}
        tabIndex={tabbable ? 0 : -1}
        aria-current={selected || undefined}
        aria-keyshortcuts={`${canTrade ? "B S " : ""}Delete Alt+ArrowUp Alt+ArrowDown`}
        onClick={() => onSelect(symbol)}
        onFocus={() => onFocus(symbol)}
        onKeyDown={(event) => onKeyDown(event, symbol)}
        className="grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)_auto] gap-x-2 py-1 pr-1 pl-3 text-left outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-ring"
      >
        <SymbolName symbol={symbol} className="font-semibold" />
        <LivePrice symbol={symbol} className="text-right" />
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate text-xs text-muted-foreground">{name}</span>
          <PriceMarks symbol={symbol} className="ml-auto" />
          <CloseNote symbol={symbol} className="ml-auto shrink-0" />
        </span>
        <LiveChangePct symbol={symbol} className="text-right text-xs" />
      </button>
      <RowMenu symbol={symbol} tabbable={tabbable} canTrade={canTrade} onAction={onAction} />
    </li>
  );
});
