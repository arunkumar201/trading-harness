/** Small pictures of six features, drawn with the app's own pieces and invented numbers. */
import { BellRingIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

import { SAMPLE_SHARES } from "../catalog";
import { percent, rupees } from "./format";

const ROW = "flex items-center justify-between gap-3 py-2 text-sm";

function MarketDesk() {
  return (
    <ul className="divide-y divide-border">
      {SAMPLE_SHARES.map(({ symbol, price, change }) => (
        <li key={symbol} className={ROW}>
          <span className="min-w-0 truncate font-medium">{symbol}</span>
          <span className="num ml-auto">{rupees(price)}</span>
          <span className={cn("num w-16 text-right", change > 0 ? "text-up" : "text-down")}>
            {percent(change)}
          </span>
        </li>
      ))}
    </ul>
  );
}

function PaperTrading() {
  const orders = [
    ["Buy 25 ZELQORA", "Filled", "up"],
    ["Buy 10 KAVERIN", "Waiting", "info"],
    ["Sell 5 NIMBARRA", "Cancelled", "outline"],
  ] as const;
  return (
    <ul className="divide-y divide-border">
      {orders.map(([order, state, tone]) => (
        <li key={order} className={ROW}>
          <span className="num min-w-0 truncate">{order}</span>
          <Badge variant={tone}>{state}</Badge>
        </li>
      ))}
    </ul>
  );
}

function RiskLimits() {
  const limits = [
    ["One order", "36%", "₹71,185 of ₹2,00,000"],
    ["Shares held", "30%", "3 of 10"],
    ["One share of the account", "72%", "18% of 25%"],
  ] as const;
  return (
    <ul className="grid gap-3">
      {limits.map(([name, width, used]) => (
        <li key={name} className="grid gap-1.5">
          <span className="flex justify-between gap-3 text-sm">
            <span>{name}</span>
            <span className="num text-muted-foreground">{used}</span>
          </span>
          <span aria-hidden className="h-1.5 overflow-hidden rounded-full bg-muted">
            <span className="block h-full rounded-full bg-primary" style={{ width }} />
          </span>
        </li>
      ))}
    </ul>
  );
}

function Research() {
  return (
    <ul className="grid gap-2 text-sm">
      <li className="rounded-lg border border-border p-3">
        <Badge variant="up">Bull</Badge>
        <p className="mt-1.5">Cash from operations kept pace with profit.</p>
        <p className="text-xs text-muted-foreground">Invented filing</p>
      </li>
      <li className="rounded-lg border border-border p-3">
        <Badge variant="down">Bear</Badge>
        <p className="mt-1.5">Customers are taking longer to pay.</p>
        <p className="text-xs text-muted-foreground">Invented balance sheet</p>
      </li>
      <li className="text-xs text-muted-foreground">Bull and bear views need an AI model key.</li>
    </ul>
  );
}

function Backtests() {
  const facts = [
    ["Past data only", "A rule never sees a later day"],
    ["Charges", "Taken off each order"],
    ["Compared with", "Every share held equally"],
    ["Two runs", "Side by side"],
  ] as const;
  return (
    <dl className="divide-y divide-border">
      {facts.map(([term, value]) => (
        <div key={term} className={ROW}>
          <dt className="text-muted-foreground">{term}</dt>
          <dd className="text-right font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Alerts() {
  const rules = [
    "ZELQORA goes above ₹2,900",
    "KAVERIN goes below ₹1,700",
    "NIMBARRA RSI goes under 30",
  ];
  return (
    <ul className="divide-y divide-border">
      {rules.map((rule) => (
        <li key={rule} className="flex items-center gap-3 py-2.5 text-sm">
          <BellRingIcon aria-hidden className="size-4 shrink-0 text-primary" />
          {rule}
        </li>
      ))}
    </ul>
  );
}

export const MOCKS = {
  "market-desk": MarketDesk,
  "paper-trading": PaperTrading,
  "risk-limits": RiskLimits,
  research: Research,
  backtests: Backtests,
  alerts: Alerts,
};
