import { useBrokerPortfolio } from "@/api/queries";
import type { Broker, BrokerHolding } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatDate, formatIn, formatUnits, toneOfText } from "@/lib/format";
import { cn } from "@/lib/utils";

const KINDS: Record<BrokerHolding["asset_type"], string> = {
  equity: "Share",
  etf: "Fund (ETF)",
  currency_future: "Currency future",
};
const isShort = ({ quantity }: BrokerHolding): boolean => quantity.startsWith("-");

export function Holdings({ broker }: { broker: Broker }) {
  const { data, error, refetch } = useBrokerPortfolio(broker.id);
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label={`Loading what you hold at ${broker.title}`} rows={3} />;
  }
  return (
    <div className="grid min-w-0 gap-3">
      <p className="max-w-prose text-muted-foreground">
        {broker.sample && (
          <strong className="font-medium text-foreground">
            Made-up practice data, not a real account.{" "}
          </strong>
        )}
        As of {formatDate(data.as_of)}. Each amount stays in its own currency: nothing is converted
        or added up across currencies.
      </p>
      {data.holdings.length > 0 ? (
        <Table aria-label={`Holdings at ${broker.title}`}>
          <TableHeader>
            <TableRow>
              <TableHead>Holding</TableHead>
              <TableHead className="text-right">Quantity</TableHead>
              <TableHead className="text-right">Average price</TableHead>
              <TableHead className="text-right">Last price</TableHead>
              <TableHead className="text-right">Value</TableHead>
              <TableHead className="text-right">Profit or loss</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.holdings.map((one) => (
              <HoldingRow key={`${one.market}:${one.symbol}`} holding={one} />
            ))}
          </TableBody>
        </Table>
      ) : (
        <p>Nothing is held there.</p>
      )}
      {data.holdings.some(isShort) && (
        <p className="max-w-prose text-muted-foreground">
          Short means sold first, to be bought back later. It gains when the price falls, and its
          quantity and value are below zero.
        </p>
      )}
      <dl aria-label={`Cash at ${broker.title}`} className="flex flex-wrap gap-x-6 gap-y-2">
        {data.cash.map(({ currency, amount }) => (
          <div key={currency}>
            <dt className="text-muted-foreground">Cash in {currency}</dt>
            <dd className="font-medium tabular-nums">{formatIn(currency, amount)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function HoldingRow({ holding }: { holding: BrokerHolding }) {
  const { symbol, market, asset_type, currency, quantity, multiplier } = holding;
  const profit = formatIn(currency, holding.profit, { signed: true });
  return (
    <TableRow>
      <TableCell>
        <span className="flex items-center gap-2 font-medium">
          {symbol}
          {isShort(holding) && <Badge variant="outline">Short</Badge>}
        </span>
        <span className="text-xs text-muted-foreground">
          {KINDS[asset_type]}, {market}, {currency}
        </span>
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {formatUnits(quantity)}
        {multiplier !== 1 && (
          <span className="block text-xs text-muted-foreground">
            {quantity === "1" || quantity === "-1" ? "lot" : "lots"} of {formatUnits(multiplier)}
          </span>
        )}
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {formatIn(currency, holding.average_price)}
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {formatIn(currency, holding.last_price)}
      </TableCell>
      <TableCell className="text-right tabular-nums">{formatIn(currency, holding.value)}</TableCell>
      <TableCell className={cn("text-right tabular-nums", toneOfText(profit))}>{profit}</TableCell>
    </TableRow>
  );
}
