import { PanelRightOpenIcon } from "lucide-react";
import { memo } from "react";

import type { Position } from "@/api/types";
import { PriceMarks } from "@/components/live-price";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { useDisplay } from "@/lib/display";
import { formatPriceIn, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { openDrawer } from "@/workspace/drawer-store";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { holdingClass, type HoldingColumn } from "./columns";

interface Props {
  position: Position;
  /** Its part of the whole account in percent, as the backend last sent both. */
  share: number | null;
  columns: readonly HoldingColumn[];
  /** Someone chose these columns, so all of them show. */
  isChosen: boolean;
  /** The id of the text that explains why shares bought today can't be sold yet. */
  noteId: string;
}

/** Only the live cells inside follow the price. The row itself changes with the account. */
export const PositionRow = memo(function PositionRow({
  position,
  share,
  columns,
  isChosen,
  noteId,
}: Props) {
  useDisplay(); // drawn again when the person chooses another zone or number style
  const { symbol, currency, quantity, average_price, sellable_quantity } = position;
  const isSelected = usePreferences((state) => state.symbol === symbol);
  const selectSymbol = usePreferences((state) => state.setSymbol);
  const openTicket = useIntents((state) => state.openTicket);
  const isPartlyLocked = sellable_quantity < quantity;

  return (
    <tr className={isSelected ? "relative bg-accent" : "relative"}>
      <td className="py-1">
        {/* Its hit area covers the row, so the row works by mouse and by keyboard. */}
        <button
          type="button"
          aria-pressed={isSelected}
          className="font-medium outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset"
          onClick={() => selectSymbol(symbol)}
        >
          <SymbolName symbol={symbol} />
        </button>
        <PriceMarks symbol={symbol} className="ml-1.5" />
        <span className="block text-xs text-muted-foreground @lg:hidden">
          {formatQuantity(quantity)} at {formatPriceIn(currency, average_price)}
        </span>
      </td>
      {columns.map((column) => (
        <td key={column.key} className={cn(holdingClass(column, isChosen), "py-1")}>
          {column.cell(position, share)}
        </td>
      ))}
      <td className="num">
        <span className="relative z-1 inline-flex items-center gap-1">
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label={`Inspect ${labelOf(symbol)}`}
            title="Inspect details"
            onClick={() => openDrawer("symbol", symbol)}
            className="text-muted-foreground"
          >
            <PanelRightOpenIcon />
          </Button>
          <Button
            variant="outline"
            size="xs"
            disabled={sellable_quantity === 0}
            aria-label={`Sell ${labelOf(symbol)}`}
            aria-describedby={isPartlyLocked ? noteId : undefined}
            onClick={() => openTicket({ symbol, side: "SELL", quantity: sellable_quantity })}
          >
            Sell
          </Button>
        </span>
      </td>
    </tr>
  );
});
