import { useEffect, useState } from "react";

import { useAccount, useCan } from "@/api/queries";
import { CloseNote, LiveChangePct, LivePrice, PriceMarks } from "@/components/live-price";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SamplePricesBadge } from "@/components/sample-prices-badge";
import { SymbolName } from "@/components/symbol-name";
import { useWatchSymbols } from "@/live/hooks";
import { useIntents, usePreferences } from "@/workspace/preferences";

import type { TicketSeed } from "./draft";
import { ResultNote } from "./result-note";
import { TicketForm } from "./ticket-form";
import { usePlacement } from "./use-placement";

/** One filling-in of the form. A new symbol or a request from another panel starts a new one. */
interface Session {
  id: number;
  symbol: string;
  requestId: number | null;
  seed: TicketSeed | null;
}

function useTicketSession(): Session {
  const symbol = usePreferences((state) => state.symbol);
  const request = useIntents((state) => state.ticket);
  const [session, setSession] = useState<Session>({ id: 0, symbol, requestId: null, seed: null });

  const isNewRequest =
    request !== null && request.symbol === symbol && request.id !== session.requestId;
  if (isNewRequest) {
    setSession({ id: session.id + 1, symbol, requestId: request.id, seed: request });
  } else if (symbol !== session.symbol) {
    setSession({ id: session.id + 1, symbol, requestId: session.requestId, seed: null });
  }

  // Taken, so opening this panel again later doesn't fill in an old request.
  useEffect(() => {
    if (request) useIntents.setState({ ticket: null });
  }, [request]);

  return session;
}

export function OrderTicketPanel() {
  const session = useTicketSession();
  const account = useAccount();
  const placement = usePlacement();
  const canTrade = useCan("trader");
  const canAllow = useCan("admin");
  useWatchSymbols([session.symbol]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex flex-col gap-1 border-b px-3 py-2">
        <div className="flex items-center justify-between gap-2">
          <p className="text-xs text-muted-foreground">Paper order</p>
          <SamplePricesBadge className="ml-auto" />
          <SampleBadge label="Paper money" />
        </div>
        <div className="flex flex-wrap items-baseline gap-x-2">
          <h2 className="min-w-0 text-base font-semibold">
            <SymbolName symbol={session.symbol} />
          </h2>
          <LivePrice symbol={session.symbol} className="ml-auto text-base font-semibold" />
          <LiveChangePct symbol={session.symbol} />
          <CloseNote symbol={session.symbol} className="w-full text-right" />
          <PriceMarks symbol={session.symbol} className="w-full justify-end" />
        </div>
      </header>
      {account.data?.kill_switch.engaged && (
        <div role="status" className="border-b px-3 py-2">
          <p className="font-medium text-destructive">Trading is stopped</p>
          <p className="text-muted-foreground">
            {account.data.kill_switch.reason ?? "New paper orders are blocked."}{" "}
            {canAllow
              ? 'Use "Allow trading again" in the top bar to go on.'
              : "An admin can allow trading again."}
          </p>
        </div>
      )}
      {placement.outcome && <ResultNote outcome={placement.outcome} onClose={placement.clear} />}
      {!canTrade ? (
        <EmptyState title="You can look, but not trade">
          Your login only reads. An admin can change that.
        </EmptyState>
      ) : account.data ? (
        <TicketForm
          key={session.id}
          symbol={session.symbol}
          seed={session.seed}
          account={account.data}
          placement={placement}
        />
      ) : account.isError ? (
        <ErrorState error={account.error} onRetry={() => void account.refetch()} />
      ) : (
        <LoadingState label="Loading the paper account" />
      )}
    </div>
  );
}
