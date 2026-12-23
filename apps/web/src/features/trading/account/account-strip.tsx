import type { ReactNode } from "react";

import { useAccount, useCan } from "@/api/queries";
import type { AccountSnapshot } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatInr, formatInrWhole, formatPercent, formatSignedInr, toneClass } from "@/lib/format";
import { toNumber } from "@/lib/money";
import { cn } from "@/lib/utils";
import { useWatchSymbols } from "@/live/hooks";

import { KillSwitch } from "./kill-switch";
import { useLiveHoldings } from "./use-live-holdings";

export function AccountStrip() {
  const { data: account, isError, refetch } = useAccount();
  // Anyone who trades may stop. Going on again is for an admin.
  const canStop = useCan("trader");
  const canAllow = useCan("admin");
  if (!account) {
    return (
      <div role="status" className="flex h-12 items-center gap-2 whitespace-nowrap">
        {isError ? (
          <>
            <span className="text-destructive">Paper account did not load</span>
            <Button size="xs" variant="outline" onClick={() => void refetch()}>
              Try again
            </Button>
          </>
        ) : (
          <span className="text-muted-foreground">Loading paper account</span>
        )}
      </div>
    );
  }
  const { engaged } = account.kill_switch;
  return (
    <section
      aria-label="Paper account"
      className="flex h-12 items-center gap-3 whitespace-nowrap sm:gap-4"
    >
      <SampleBadge label="Paper money" className="hidden lg:inline-flex" />
      <LiveFigures account={account} />
      {engaged && (
        <p className="rounded-sm bg-destructive px-1.5 py-0.5 text-xs font-semibold text-background">
          <span className="sm:hidden">Stopped</span>
          <span className="hidden sm:inline">Trading stopped</span>
        </p>
      )}
      {(engaged ? canAllow : canStop) && <KillSwitch engaged={engaged} />}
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
    <dl className="flex items-center gap-4">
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
