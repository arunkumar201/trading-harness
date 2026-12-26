import { useAccount } from "@/api/queries";
import type { Position } from "@/api/types";
import { ExportButton } from "@/components/export-button";
import { csvTime, csvTimeTitle, type Column } from "@/lib/csv";
import { exchangeOf, tickerOf } from "@/lib/instrument";
import { useFeed } from "@/live/hooks";

import { toPaise } from "../account/paise";
import { costOf } from "../account/use-live-holdings";

interface Row {
  position: Position;
  /** In paise or cents, the live price on the screen or the account's own last one. */
  last: number;
  prices: "Sample" | "Market";
  at: string;
}

const amount = (paise: number): string => (paise / 100).toFixed(2);

const columnsFor = (isMixed: boolean): readonly Column<Row>[] => {
  const unit = isMixed ? "" : " (INR)";
  return [
    { title: "Symbol", value: ({ position }) => tickerOf(position.symbol) },
    { title: "Exchange", value: ({ position }) => exchangeOf(position.symbol) },
    ...(isMixed ? [{ title: "Currency", value: ({ position }: Row) => position.currency }] : []),
    { title: "Quantity", value: ({ position }) => position.quantity },
    { title: "Can be sold now", value: ({ position }) => position.sellable_quantity },
    { title: `Average price${unit}`, value: ({ position }) => position.average_price },
    { title: `Last price${unit}`, value: ({ last }) => amount(last) },
    { title: `Invested${unit}`, value: ({ position }) => amount(costOf(position)) },
    { title: `Value${unit}`, value: ({ position, last }) => amount(last * position.quantity) },
    {
      title: `Unrealised P&L${unit}`,
      value: ({ position, last }) => amount(last * position.quantity - costOf(position)),
    },
    { title: csvTimeTitle("Exported"), value: ({ at }) => csvTime(at) },
    { title: "Prices", value: ({ prices }) => prices },
    { title: "Money", value: () => "Paper" },
  ];
};

const COLUMNS = columnsFor(false);
/** With several currencies each row names its own. */
const MIXED_COLUMNS = columnsFor(true);

/** The shares held, at the prices that the screen shows at the press. */
export function HoldingsExport() {
  const { data: account } = useAccount();
  const { quotes } = useFeed();
  if (!account) return null;
  const { positions, synthetic, total } = account;
  return (
    <ExportButton
      what="holdings"
      fileName="holdings"
      columns={total ? MIXED_COLUMNS : COLUMNS}
      disabled={!positions.length}
      load={async () => ({
        isWhole: true,
        rows: positions.map((position): Row => ({
          position,
          last: toPaise(quotes.get(position.symbol)?.last ?? position.last_price),
          prices: synthetic ? "Sample" : "Market",
          at: new Date().toISOString(),
        })),
      })}
    />
  );
}
