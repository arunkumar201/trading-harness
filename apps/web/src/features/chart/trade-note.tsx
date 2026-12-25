import type { BacktestTrade } from "@/api/types";
import { Button } from "@/components/ui/button";
import { formatDate, formatPrice, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { useIntents } from "@/workspace/preferences";

import { istDay } from "./time";

const hide = () => useIntents.setState({ chartTrade: null });

/** Says in words which trade of a backtest is marked, so that no one takes it for a paper order. */
export function TradeNote({
  trade,
  firstBar,
}: {
  trade: BacktestTrade;
  /** The start of the chart, which may be after an old trade. */
  firstBar: number | undefined;
}) {
  const { symbol, quantity, entry_day, entry_price, exit_day, exit_price } = trade;
  const isBefore = (day: string) =>
    firstBar !== undefined && Date.parse(day) / 1000 < istDay(firstBar * 1000);
  return (
    <div role="status" className="flex shrink-0 items-center gap-2 border-b px-2 py-0.5 text-xs">
      <span>
        Backtest trade, not a paper order: {formatQuantity(quantity)} {labelOf(symbol)}, in{" "}
        {formatDate(entry_day)} at {formatPrice(entry_price)},{" "}
        {exit_day === null
          ? "still held at the end"
          : `out ${formatDate(exit_day)} at ${formatPrice(exit_price)}`}
        .
        {exit_day !== null && isBefore(exit_day)
          ? " This trade ended before the chart starts, so it is not marked."
          : isBefore(entry_day) && " The chart starts after this trade began."}
      </span>
      <Button size="xs" variant="ghost" onClick={hide}>
        Hide trade
      </Button>
    </div>
  );
}
