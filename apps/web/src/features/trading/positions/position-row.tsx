import { memo } from "react";

import type { Money, Position } from "@/api/types";
import { PriceMarks } from "@/components/live-price";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { formatPercent, formatPrice, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { percentOf, toPaise, toRupees } from "../account/paise";
import { costOf } from "../account/use-live-holdings";
import { LastCell, PnlCell, ValueCell } from "./live-cells";

interface Props {
  position: Position;
  /** Of the whole account, as the backend last sent it. */
  equity: Money;
  /** The id of the text that explains why shares bought today can't be sold yet. */
  noteId: string;
}

/** Only the live cells inside follow the price. The row itself changes with the account. */
export const PositionRow = memo(function PositionRow({ position, equity, noteId }: Props) {
  const { symbol, quantity, average_price, sellable_quantity } = position;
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
          {formatQuantity(quantity)} at {formatPrice(average_price)}
        </span>
      </td>
      <td className="num hidden @lg:table-cell">{formatQuantity(quantity)}</td>
      <td className="num hidden @lg:table-cell">{formatPrice(average_price)}</td>
      <td className="num hidden @xs:table-cell">
        <LastCell position={position} />
      </td>
      <td className="num hidden @3xl:table-cell">{formatPrice(toRupees(costOf(position)))}</td>
      <td className="num hidden @xl:table-cell">
        <ValueCell position={position} />
      </td>
      <td className="num py-1">
        <PnlCell position={position} />
      </td>
      <td className="num hidden @3xl:table-cell">
        {formatPercent(percentOf(toPaise(position.market_value), toPaise(equity)), {
          signed: false,
        })}
      </td>
      <td className="num">
        <Button
          variant="outline"
          size="xs"
          className="relative z-1"
          disabled={sellable_quantity === 0}
          aria-label={`Sell ${labelOf(symbol)}`}
          aria-describedby={isPartlyLocked ? noteId : undefined}
          onClick={() => openTicket({ symbol, side: "SELL", quantity: sellable_quantity })}
        >
          Sell
        </Button>
      </td>
    </tr>
  );
});
