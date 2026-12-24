import type { ReactNode } from "react";

import type { Money, Position } from "@/api/types";
import { LiveChangePct } from "@/components/live-price";
import { formatPercent, formatPrice, formatQuantity } from "@/lib/format";
import { compareKeys } from "@/lib/instrument";
import { cn } from "@/lib/utils";

import type { HoldingKey, HoldingSort } from "../url-params";
import { percentOf, toPaise, toRupees } from "../account/paise";
import { costOf } from "../account/use-live-holdings";
import { LastCell, PnlCell, ValueCell } from "./live-cells";

export interface HoldingColumn {
  key: Exclude<HoldingKey, "symbol">;
  label: string;
  title?: string;
  /** From which panel width the column shows, until someone chooses the columns. */
  from: string;
  cell: (position: Position, equity: Money) => ReactNode;
  /**
   * What the column is sorted by. From the account's own last prices and not the live ones: rows
   * that change places with a tick can't be pressed. Left out where the account has no such figure.
   */
  sortBy?: (position: Position) => number;
}

/** Not drawn at all until someone chooses it, so that it costs nothing. */
const ON_REQUEST = "hidden";

export const HOLDING_COLUMNS: readonly HoldingColumn[] = [
  {
    key: "quantity",
    sortBy: ({ quantity }) => quantity,
    label: "Quantity",
    from: "hidden @lg:table-cell",
    cell: ({ quantity }) => formatQuantity(quantity),
  },
  {
    key: "sellable",
    sortBy: ({ sellable_quantity }) => sellable_quantity,
    label: "Can be sold",
    title: "Shares that can be sold now",
    from: ON_REQUEST,
    cell: ({ sellable_quantity }) => formatQuantity(sellable_quantity),
  },
  {
    key: "average",
    sortBy: ({ average_price }) => toPaise(average_price),
    label: "Average",
    title: "Average price paid",
    from: "hidden @lg:table-cell",
    cell: ({ average_price }) => formatPrice(average_price),
  },
  {
    key: "last",
    sortBy: ({ last_price }) => toPaise(last_price),
    label: "Last",
    from: "hidden @xs:table-cell",
    cell: (position) => <LastCell position={position} />,
  },
  {
    key: "day",
    label: "Day %",
    title: "Change of the price since the close before",
    from: ON_REQUEST,
    cell: ({ symbol }) => <LiveChangePct symbol={symbol} />,
  },
  {
    key: "invested",
    sortBy: costOf,
    label: "Invested",
    from: "hidden @3xl:table-cell",
    cell: (position) => formatPrice(toRupees(costOf(position))),
  },
  {
    key: "value",
    sortBy: ({ market_value }) => toPaise(market_value),
    label: "Value",
    from: "hidden @xl:table-cell",
    cell: (position) => <ValueCell position={position} />,
  },
  {
    key: "pnl",
    label: "P&L",
    from: "",
    sortBy: (position) => toPaise(position.market_value) - costOf(position),
    cell: (position) => <PnlCell position={position} />,
  },
  {
    key: "share",
    sortBy: ({ market_value }) => toPaise(market_value),
    label: "Of equity",
    from: "hidden @3xl:table-cell",
    cell: (position, equity) =>
      formatPercent(percentOf(toPaise(position.market_value), toPaise(equity)), { signed: false }),
  },
];

/** The columns to draw. Null shows as many as fit, and chosen ones scroll sideways where they don't. */
export const shownHoldings = (chosen: readonly string[] | null): readonly HoldingColumn[] =>
  HOLDING_COLUMNS.filter(({ key, from }) => (chosen ? chosen.includes(key) : from !== ON_REQUEST));

export const holdingClass = ({ from }: HoldingColumn, isChosen: boolean): string =>
  cn("num", !isChosen && from);

/** As the account sends them, by symbol, or by one column with the largest or the smallest first. */
export function sortHoldings(
  positions: readonly Position[],
  sort: HoldingSort | null,
): readonly Position[] {
  if (!sort) return positions;
  const direction = sort.descending ? -1 : 1;
  const by = HOLDING_COLUMNS.find(({ key }) => key === sort.key)?.sortBy;
  return positions.toSorted(
    (a, b) =>
      direction * (by ? by(a) - by(b) : 0) ||
      (by ? 1 : direction) * compareKeys(a.symbol, b.symbol),
  );
}
