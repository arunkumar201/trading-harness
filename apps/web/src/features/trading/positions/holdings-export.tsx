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
  /** In paise, the live price on the screen or the account's own last one. */
  last: number;
  prices: "Sample" | "Market";
  at: string;
}

const rupees = (paise: number): string => (paise / 100).toFixed(2);

const COLUMNS: readonly Column<Row>[] = [
  { title: "Symbol", value: ({ position }) => tickerOf(position.symbol) },
  { title: "Exchange", value: ({ position }) => exchangeOf(position.symbol) },
  { title: "Quantity", value: ({ position }) => position.quantity },
  { title: "Can be sold now", value: ({ position }) => position.sellable_quantity },
  { title: "Average price (INR)", value: ({ position }) => position.average_price },
  { title: "Last price (INR)", value: ({ last }) => rupees(last) },
  { title: "Invested (INR)", value: ({ position }) => rupees(costOf(position)) },
  { title: "Value (INR)", value: ({ position, last }) => rupees(last * position.quantity) },
  {
    title: "Unrealised P&L (INR)",
    value: ({ position, last }) => rupees(last * position.quantity - costOf(position)),
  },
  { title: csvTimeTitle("Exported"), value: ({ at }) => csvTime(at) },
  { title: "Prices", value: ({ prices }) => prices },
  { title: "Money", value: () => "Paper" },
];

/** The shares held, at the prices that the screen shows at the press. */
export function HoldingsExport() {
  const { data: account } = useAccount();
  const { quotes } = useFeed();
  if (!account) return null;
  const { positions, synthetic } = account;
  return (
    <ExportButton
      what="holdings"
      fileName="holdings"
      columns={COLUMNS}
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
