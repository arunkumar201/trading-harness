import type { ReactNode } from "react";

import { useAccount } from "@/api/queries";
import type { AccountSnapshot } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatInr, formatInrWhole, formatPercent, formatSignedInr, toneClass } from "@/lib/format";
import { toNumber } from "@/lib/money";
import { cn } from "@/lib/utils";
import { useWatchSymbols } from "@/live/hooks";

import { TradingState } from "./trading-state";
import { useLiveHoldings } from "./use-live-holdings";

export function AccountStrip() {
  const { data: account, isError, refetch } = useAccount();
  // One place for all cases, so a stop that is on its way isn't lost when the account loads.
  return (
    <section
      aria-label="Paper account"
      className="flex h-12 items-center gap-2 whitespace-nowrap sm:gap-4"
    >
      {account ? (
        <>
          <SampleBadge label="Paper money" className="hidden lg:inline-flex" />
          <LiveFigures account={account} />
        </>
      ) : (
        <div role="status" className="flex items-center gap-2">
          {isError ? (
            <>
              <span className="hidden text-destructive sm:inline">Paper account did not load</span>
              <span className="text-destructive sm:hidden">No account</span>
              <Button size="xs" variant="outline" onClick={() => void refetch()}>
                Try again
              </Button>
            </>
          ) : (
            <span className="text-muted-foreground">Loading paper account</span>
          )}
        </div>
      )}
      <TradingState account={account} />
    </section>
  );
}

function LiveFigures({ account }: { account: AccountSnapshot }) {
  const { positions, cash } = account;
  const start = toNumber(account.starting_cash);
  useWatchSymbols(positions.map((position) => position.symbol));
  // Cash held for waiting orders is still in `cash`, so nothing is missing or counted twice.
  const equity = toNumber(cash) + useLiveHoldings(positions);
  const pnl = equity - start;
  return (
    <dl
      className={cn(
        "flex items-center gap-4",
        // Two buttons and the state need the room on a phone.
        account.trading_state === "REDUCING" && "max-sm:hidden",
      )}
    >
      <Figure name="Equity" title={formatInr(equity)}>
        {formatInrWhole(equity)}
      </Figure>
      <Figure name="P&L since start" className="hidden md:block">
        <span className={toneClass(pnl)}>
          {formatSignedInr(pnl)} {formatPercent(start ? (pnl / start) * 100 : null)}
        </span>
      </Figure>
      <Figure name="Cash" title={formatInr(cash)} className="hidden xl:block">
        {formatInrWhole(cash)}
      </Figure>
    </dl>
  );
}

function Figure({
  name,
  title,
  className,
  children,
}: {
  name: string;
  title?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={cn("leading-tight", className)}>
      <dt className="text-2xs text-muted-foreground">{name}</dt>
      <dd className="font-medium" title={title}>
        {children}
      </dd>
    </div>
  );
}
