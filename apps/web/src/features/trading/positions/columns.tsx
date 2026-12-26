import type { ReactNode } from "react";

import type { Position } from "@/api/types";
import { LiveChangePct } from "@/components/live-price";
import { formatPercent, formatPriceIn, formatQuantity } from "@/lib/format";
import { compareKeys } from "@/lib/instrument";
import { cn } from "@/lib/utils";

import type { HoldingKey, HoldingSort } from "../url-params";
import { toPaise, toRupees } from "../account/paise";
import { costOf } from "../account/use-live-holdings";
import { LastCell, PnlCell, ValueCell } from "./live-cells";

export interface HoldingColumn {
  key: Exclude<HoldingKey, "symbol">;
  label: string;
  title?: string;
  /** From which panel width the column shows, until someone chooses the columns. */
  from: string;
  /** `share` is its part of the whole account, in percent. */
  cell: (position: Position, share: number | null) => ReactNode;
  /**
   * What the column is sorted by. From the account's own last prices and not the live ones: rows
   * that change places with a tick can't be pressed. Left out where the account has no such figure.
   */
  sortBy?: (position: Position) => number;
  /** `sortBy` is an amount in the currency of the share, so that dollars need a rate first. */
  isMoney?: true;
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
    isMoney: true,
    label: "Average",
    title: "Average price paid",
    from: "hidden @lg:table-cell",
    cell: ({ average_price, currency }) => formatPriceIn(currency, average_price),
  },
  {
    key: "last",
    sortBy: ({ last_price }) => toPaise(last_price),
    isMoney: true,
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
    isMoney: true,
    label: "Invested",
    from: "hidden @3xl:table-cell",
    cell: (position) => formatPriceIn(position.currency, toRupees(costOf(position))),
  },
  {
    key: "value",
    sortBy: ({ market_value }) => toPaise(market_value),
    isMoney: true,
    label: "Value",
    from: "hidden @xl:table-cell",
    cell: (position) => <ValueCell position={position} />,
  },
  {
    key: "pnl",
    label: "P&L",
    from: "",
    sortBy: (position) => toPaise(position.market_value) - costOf(position),
    isMoney: true,
    cell: (position) => <PnlCell position={position} />,
  },
  {
    key: "share",
    sortBy: ({ market_value }) => toPaise(market_value),
    isMoney: true,
    label: "Of equity",
    from: "hidden @3xl:table-cell",
    cell: (_, share) => formatPercent(share, { signed: false }),
  },
];

/** The columns to draw. Null shows as many as fit, and chosen ones scroll sideways where they don't. */
export const shownHoldings = (chosen: readonly string[] | null): readonly HoldingColumn[] =>
  HOLDING_COLUMNS.filter(({ key, from }) => (chosen ? chosen.includes(key) : from !== ON_REQUEST));

export const holdingClass = ({ from }: HoldingColumn, isChosen: boolean): string =>
  cn("num", !isChosen && from);

/**
 * As the account sends them, by symbol, or by one column with the largest or the smallest first.
 * `rupees` are for one unit of a currency.
 */
export function sortHoldings(
  positions: readonly Position[],
  sort: HoldingSort | null,
  rupees: (currency: string) => number,
): readonly Position[] {
  if (!sort) return positions;
  const direction = sort.descending ? -1 : 1;
  const column = HOLDING_COLUMNS.find(({ key }) => key === sort.key);
  const by =
    column?.sortBy &&
    ((position: Position) =>
      (column.sortBy?.(position) ?? 0) * (column.isMoney ? rupees(position.currency) : 1));
  return positions.toSorted(
    (a, b) =>
      direction * (by ? by(a) - by(b) : 0) ||
      (by ? 1 : direction) * compareKeys(a.symbol, b.symbol),
  );
}
