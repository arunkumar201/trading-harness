import type { BacktestReport } from "@/api/types";
import { Button } from "@/components/ui/button";
import { formatDate, formatPrice, formatQuantity, formatSignedInr, toneClass } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
import { useIntents } from "@/workspace/preferences";

/** Every trade, newest first. Pressing one marks its entry and exit on the chart. */
export function TradesTable({ report }: { report: BacktestReport }) {
  const { engine, trades, trades_left_out: leftOut = 0, closed_profit } = report;
  if (!trades?.length) {
    return (
      <p className="p-3 text-muted-foreground">
        {trades
          ? "This run made no trade."
          : engine === "paper"
            ? "This run did not record its trades. Run it again to list them."
            : "A quick estimate keeps no list of trades."}
      </p>
    );
  }
  return (
    <div>
      <div
        // Scrolls, so the keyboard must be able to reach it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label="Trades"
        className="max-h-80 overflow-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
      >
        <table className="data-table">
          <caption className="px-2.5 pt-3 pb-1 text-left font-medium">
            Trades, newest first. Press a stock to see its trade on the chart
          </caption>
          <thead>
            <tr>
              <th scope="col">Stock</th>
              <th scope="col" className="num">
                Shares
              </th>
              <th scope="col">In</th>
              <th scope="col" className="num">
                Price in
              </th>
              <th scope="col">Out</th>
              <th scope="col" className="num">
                Price out
              </th>
              <th scope="col" className="num">
                After costs
              </th>
            </tr>
          </thead>
          <tbody>
            {trades.toReversed().map((trade, index) => (
              // Two sales of one holding on one day can read the same. The list never changes.
              // oxlint-disable-next-line react/no-array-index-key
              <tr key={index}>
                <td>
                  <Button
                    size="sm"
                    variant="link"
                    className="h-auto p-0"
                    aria-label={`Show the ${labelOf(trade.symbol)} trade of ${formatDate(trade.entry_day)} on the chart`}
                    onClick={() => useIntents.getState().showTrade(trade)}
                  >
                    {labelOf(trade.symbol)}
                  </Button>
                </td>
                <td className="num">{formatQuantity(trade.quantity)}</td>
                <td>{formatDate(trade.entry_day)}</td>
                <td className="num">{formatPrice(trade.entry_price)}</td>
                <td>{trade.exit_day === null ? "Still held" : formatDate(trade.exit_day)}</td>
                <td className="num">{formatPrice(trade.exit_price)}</td>
                <td className={`num ${toneClass(toNumber(trade.net_profit))}`}>
                  {formatSignedInr(trade.net_profit)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="px-2.5 py-1.5 text-muted-foreground">
        Shares sold made {formatSignedInr(closed_profit)} after costs, with any cash for part shares
        at a split.
        {leftOut > 0 &&
          ` ${formatQuantity(leftOut)} older trades are not in this list, but are in that sum.`}
      </p>
    </div>
  );
}
