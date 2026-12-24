import { useEffect, useState } from "react";

import { useAccount, useAccountIsSample } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { AccountSnapshot } from "@/api/types";
import { CloseNote, LiveChangePct, LivePrice, PriceMarks } from "@/components/live-price";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SamplePricesBadge } from "@/components/sample-prices-badge";
import { SymbolName } from "@/components/symbol-name";
import { isIndex, tickerOf } from "@/lib/instrument";
import { useWatchSymbols } from "@/live/hooks";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { asSentence } from "../account/stop-bar";
import type { TicketSeed } from "./draft";
import { ResultNote } from "./result-note";
import { TicketForm } from "./ticket-form";
import { usePlacement, type Outcome } from "./use-placement";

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

/** The order can fill or be cancelled while its message is still open, so tell its newest state. */
function asItIsNow(outcome: Outcome, account: AccountSnapshot | undefined): Outcome {
  if (outcome.kind !== "answered") return outcome;
  const order = account?.orders.find(({ id }) => id === outcome.order.id);
  return order ? { ...outcome, order } : outcome;
}

export function OrderTicketPanel() {
  const session = useTicketSession();
  const account = useAccount();
  const saidAbove = useAccountIsSample();
  const placement = usePlacement();
  const refusal = useRefusal("trader", "Placing orders");
  useWatchSymbols([session.symbol]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* The account strip over every view marks the money, and the prices when all of it is a sample. */}
      <header className="border-b px-3 py-1.5">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <h2 className="min-w-0 text-base font-semibold">
            <SymbolName symbol={session.symbol} />
          </h2>
          <LivePrice symbol={session.symbol} className="ml-auto text-base font-semibold" />
          <LiveChangePct symbol={session.symbol} />
          <PriceMarks symbol={session.symbol} className="w-full justify-end" />
          <CloseNote symbol={session.symbol} className="w-full text-right text-2xs" />
        </div>
        {!saidAbove && <SamplePricesBadge />}
      </header>
      {account.data && account.data.trading_state !== "ACTIVE" && (
        // The bar over every view has the way back. Here it only says why the form is off.
        <p
          role="status"
          title={account.data.trading_state_reason ?? undefined}
          className="truncate border-b px-3 py-1.5 text-xs text-muted-foreground"
        >
          <strong className="font-medium text-destructive">
            {account.data.trading_state === "HALTED"
              ? "Trading is stopped"
              : "Only sells go through"}
          </strong>
          {". "}
          {asSentence(account.data.trading_state_reason ?? "New paper orders are blocked")}
        </p>
      )}
      {refusal && (
        <p role="note" className="border-b px-3 py-1.5 text-xs text-muted-foreground">
          {refusal}
        </p>
      )}
      {placement.outcome && (
        <ResultNote
          outcome={asItIsNow(placement.outcome, account.data)}
          onClose={placement.clear}
        />
      )}
      {isIndex(session.symbol) ? (
        <EmptyState title="An index can't be bought or sold">
          {tickerOf(session.symbol)} is a number that sums up many stocks. Pick a stock to place a
          paper order.
        </EmptyState>
      ) : account.data ? (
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
