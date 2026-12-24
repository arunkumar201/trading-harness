import { useEffect, useState } from "react";

import { useAccount } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import { CloseNote, LiveChangePct, LivePrice, PriceMarks } from "@/components/live-price";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SamplePricesBadge } from "@/components/sample-prices-badge";
import { SymbolName } from "@/components/symbol-name";
import { useWatchSymbols } from "@/live/hooks";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { asSentence } from "../account/stop-bar";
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
  const refusal = useRefusal("trader", "Placing orders");
  const mayNotAllow = useRefusal("admin", "Allowing trading again");
  useWatchSymbols([session.symbol]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex flex-col gap-1 border-b px-3 py-2">
        <div className="flex items-center justify-between gap-2">
          <p className="text-xs text-muted-foreground">Paper order</p>
          <CloseNote symbol={session.symbol} className="ml-auto" />
          <SamplePricesBadge className="lg:hidden" />
          <SampleBadge label="Paper money" className="lg:hidden" />
        </div>
        <div className="flex flex-wrap items-baseline gap-x-2">
          <h2 className="min-w-0 text-base font-semibold">
            <SymbolName symbol={session.symbol} />
          </h2>
          <LivePrice symbol={session.symbol} className="ml-auto text-base font-semibold" />
          <LiveChangePct symbol={session.symbol} />
          <PriceMarks symbol={session.symbol} className="w-full justify-end" />
        </div>
      </header>
      {account.data && account.data.trading_state !== "ACTIVE" && (
        <div role="status" className="border-b px-3 py-2">
          <p className="font-medium text-destructive">
            {account.data.trading_state === "HALTED"
              ? "Trading is stopped"
              : "Only sells go through"}
          </p>
          <p className="text-muted-foreground">
            {asSentence(account.data.trading_state_reason ?? "New paper orders are blocked")}{" "}
            {mayNotAllow
              ? "An admin can allow it again."
              : 'Use "Allow trading again" in the top bar to go on.'}
          </p>
        </div>
      )}
      {refusal && (
        <p role="note" className="border-b px-3 py-2 text-muted-foreground">
          {refusal}
        </p>
      )}
      {placement.outcome && <ResultNote outcome={placement.outcome} onClose={placement.clear} />}
      {account.data ? (
        <TicketForm
          key={session.id}
          symbol={session.symbol}
          seed={session.seed}
          account={account.data}
          placement={placement}
          refused={refusal !== null}
        />
      ) : account.isError ? (
        <ErrorState error={account.error} onRetry={() => void account.refetch()} />
      ) : (
        <LoadingState label="Loading the paper account" />
      )}
    </div>
  );
}
