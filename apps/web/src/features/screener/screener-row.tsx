import { CheckIcon, PanelRightOpenIcon, PlusIcon } from "lucide-react";
import { memo, type KeyboardEvent } from "react";

import { PriceMarks } from "@/components/live-price";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { useDisplay } from "@/lib/display";
import { labelOf, tickerOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { openDrawer } from "@/workspace/drawer-store";

import { columnClass, type Column } from "./columns";
import type { ScreenerItem, SortKey } from "./screen";

interface Props {
  item: ScreenerItem;
  /** Place in the whole result, from 0. */
  index: number;
  columns: readonly Column[];
  /** Someone chose these columns, so all of them show. */
  isChosen: boolean;
  sortedBy: SortKey;
  showExchange: boolean;
  selected: boolean;
  watched: boolean;
  tabbable: boolean;
  onSelect: (symbol: string) => void;
  onFocus: (symbol: string) => void;
  onKeyDown: (event: KeyboardEvent, index: number) => void;
  onToggleWatch: (symbol: string) => void;
}

export const ScreenerTableRow = memo(function ScreenerTableRow({
  item,
  index,
  columns,
  isChosen,
  sortedBy,
  showExchange,
  selected,
  watched,
  tabbable,
  onSelect,
  onFocus,
  onKeyDown,
  onToggleWatch,
}: Props) {
  useDisplay(); // drawn again when the person chooses another zone or number style
  const { symbol, name } = item;
  const tabIndex = tabbable ? 0 : -1;
  return (
    <tr
      // The header is row 1.
      aria-rowindex={index + 2}
      className={cn("group relative z-0", selected && "bg-accent")}
    >
      <td className="px-2!">
        {selected && (
          <span aria-hidden className="absolute inset-y-0 left-0 border-l-[3px] border-primary" />
        )}
        <span className="flex items-center gap-1">
          {/* The button covers the whole row, so a click anywhere selects it. */}
          <button
            type="button"
            data-symbol={symbol}
            title={name}
            tabIndex={tabIndex}
            aria-current={selected || undefined}
            onClick={() => onSelect(symbol)}
            onFocus={() => onFocus(symbol)}
            onKeyDown={(event) => onKeyDown(event, index)}
            className="block min-w-0 flex-1 truncate text-left font-semibold outline-none after:absolute after:inset-0 focus-visible:after:inset-ring-2 focus-visible:after:inset-ring-ring"
          >
            {showExchange ? <SymbolName symbol={symbol} /> : tickerOf(symbol)}
          </button>
          <PriceMarks symbol={symbol} />
        </span>
      </td>
      {columns.map((column) => (
        <td key={column.key} className={cn(columnClass(column, sortedBy, isChosen), "px-2!")}>
          {column.cell(item)}
        </td>
      ))}
      <td className="p-0! text-center">
        <span className="inline-flex items-center gap-0.5">
          <Button
            variant="ghost"
            size="icon-xs"
            tabIndex={tabIndex}
            aria-label={
              watched
                ? `Remove ${labelOf(symbol)} from watchlist`
                : `Add ${labelOf(symbol)} to watchlist`
            }
            title={watched ? "Remove from watchlist" : "Add to watchlist"}
            onClick={() => onToggleWatch(symbol)}
            className={cn("relative z-10", watched ? "text-primary" : "text-muted-foreground")}
          >
            {watched ? <CheckIcon /> : <PlusIcon />}
          </Button>
          <Button
            variant="ghost"
            size="icon-xs"
            tabIndex={tabIndex}
            aria-label={`Inspect ${labelOf(symbol)}`}
            title="Inspect details"
            onClick={() => openDrawer("symbol", symbol)}
            className="relative z-10 text-muted-foreground opacity-65 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
          >
            <PanelRightOpenIcon />
          </Button>
        </span>
      </td>
    </tr>
  );
});
