import { useEffect, useRef, type ReactNode } from "react";

import { errorMessage } from "@/api/client";
import { useSaveAssistantFact } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import { useCreateAlert, useHasServerAlerts, useServerAlerts } from "@/api/tool-queries";
import type { ServerAlert } from "@/api/types";
import { Button } from "@/components/ui/button";
import { alertName, isTriggerMet, triggerText } from "@/lib/alert-trigger";
import { formatInr } from "@/lib/format";
import { labelOf, toKey } from "@/lib/instrument";
import { useQuoteValue, useWatchSymbols } from "@/live/hooks";
import { useIntents, usePreferences, watchedIn } from "@/workspace/preferences";

import { answerProposal, useProposals, type Proposal } from "./proposal";

type AlertProposal = Extract<Proposal, { kind: "alert" }>;
type WatchlistProposal = Extract<Proposal, { kind: "watchlist" }>;
type MemoryProposal = Extract<Proposal, { kind: "memory" }>;

/** A change that only the person's press makes, through the same call as the screens. */
export function ProposalCard({ id, proposal }: { id: string; proposal: Proposal }) {
  if (proposal.kind === "memory") return <MemoryCard id={id} proposal={proposal} />;
  return proposal.kind === "alert" ? (
    <AlertCard id={id} proposal={proposal} />
  ) : (
    <WatchlistCard id={id} proposal={proposal} />
  );
}

interface CardProps {
  id: string;
  title: string;
  children: ReactNode;
  confirm: string;
  /** Why it can't be confirmed here, in place of the buttons. */
  blocked: ReactNode;
  busy?: boolean;
  error?: string | null;
  done: string;
  onConfirm: () => void;
}

function Card(props: CardProps) {
  const { id, title, children, confirm, blocked, busy = false, error, done, onConfirm } = props;
  const answer = useProposals(({ answers }) => answers[id]);
  const card = useRef<HTMLDivElement>(null);
  // The pressed button goes away with the answer, and the keyboard must not be left nowhere.
  useEffect(() => {
    if (answer && document.activeElement === document.body) {
      card.current?.focus({ preventScroll: true });
    }
  }, [answer]);
  return (
    <div
      ref={card}
      role="group"
      aria-label={title}
      tabIndex={-1}
      className="flex flex-col gap-2 rounded-md border bg-card p-3 outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <p className="font-semibold">{title}</p>
      {children}
      <p role="status" className={error ? "text-destructive" : "text-muted-foreground"}>
        {answer === "done" && done}
        {answer === "dismissed" && "You dismissed this. Nothing was changed."}
        {!answer && (error ?? "Nothing is changed until you confirm.")}
      </p>
      {!answer && blocked}
      {!answer && !blocked && (
        <div className="flex gap-2">
          <Button
            size="sm"
            aria-disabled={busy}
            className="aria-disabled:opacity-50"
            onClick={() => !busy && onConfirm()}
          >
            {confirm}
          </Button>
          <Button size="sm" variant="outline" onClick={() => answerProposal(id, "dismissed")}>
            Dismiss
          </Button>
        </div>
      )}
    </div>
  );
}

const isSame = (proposal: AlertProposal, kept: ServerAlert): boolean =>
  kept.status === "active" &&
  kept.instrument_id === proposal.alert.instrument_id &&
  triggerText(kept.trigger) === triggerText(proposal.alert.trigger);

/** The price that makes the alert true already, or null. It would tell at once, which nobody means. */
function useAlreadyTrue(id: string, { symbol, alert }: AlertProposal): string | null {
  const key = toKey(symbol);
  const isOpen = useProposals(({ answers }) => !answers[id]);
  useWatchSymbols(isOpen ? [key] : []);
  return useQuoteValue(key, (quote) =>
    quote && isTriggerMet(alert.trigger, quote) ? formatInr(quote.last) : null,
  );
}

function AlertCard({ id, proposal }: { id: string; proposal: AlertProposal }) {
  const create = useCreateAlert();
  const { alert } = proposal;
  const onServer = useHasServerAlerts().data;
  const kept = useServerAlerts().data?.data.alerts.some((alert) => isSame(proposal, alert));
  const refusal = useRefusal("trader", "Setting an alert");
  const openPanel = useIntents((state) => state.openPanel);
  const priceNow = useAlreadyTrue(id, proposal);
  let blocked: ReactNode = refusal && <p>{refusal}</p>;
  if (!refusal && onServer === false) {
    blocked = (
      <div className="flex flex-col items-start gap-2">
        <p>Without live prices, alerts are kept in this browser. Set it in the Alerts panel.</p>
        <Button size="sm" variant="outline" onClick={() => openPanel("alerts")}>
          Open Alerts
        </Button>
      </div>
    );
  } else if (!refusal && kept) {
    blocked = <p>You already have this alert, so there is nothing to confirm.</p>;
  } else if (!refusal && priceNow) {
    blocked = <p>This is already true: the price is {priceNow} now. Ask for another level.</p>;
  }
  return (
    <Card
      id={id}
      title={`Alert for ${labelOf(proposal.symbol)}`}
      confirm="Set alert"
      done="The alert is set. It is in the Alerts panel, and it tells you once."
      blocked={blocked}
      busy={create.isPending}
      error={create.error && `The alert is not set. ${errorMessage(create.error)}`}
      onConfirm={() =>
        // Named as the Alerts panel names its own, which then doesn't say the rule twice.
        create.mutate(
          { ...alert, name: alertName(alert.instrument_id, alert.trigger) },
          { onSuccess: () => answerProposal(id, "done") },
        )
      }
    >
      <p>{triggerText(proposal.alert.trigger)}</p>
    </Card>
  );
}

function WatchlistCard({ id, proposal }: { id: string; proposal: WatchlistProposal }) {
  const { action, symbols } = proposal;
  const { addToWatchlist, removeFromWatchlist } = usePreferences();
  const watchlist = usePreferences(watchedIn);
  const isAdd = action === "add";
  const left = symbols.filter((symbol) => watchlist.includes(symbol) !== isAdd);
  const names = symbols.map(labelOf).join(", ");
  return (
    <Card
      id={id}
      title={isAdd ? "Add to your watchlist" : "Remove from your watchlist"}
      confirm={isAdd ? "Add to watchlist" : "Remove from watchlist"}
      done={isAdd ? "Added to your watchlist." : "Removed from your watchlist."}
      blocked={
        !left.length && (
          <p>{isAdd ? "All of it is on your watchlist already." : "None of it is on your list."}</p>
        )
      }
      onConfirm={() => {
        left.forEach(isAdd ? addToWatchlist : removeFromWatchlist);
        answerProposal(id, "done");
      }}
    >
      <p>{names}</p>
    </Card>
  );
}

function MemoryCard({ id, proposal }: { id: string; proposal: MemoryProposal }) {
  const save = useSaveAssistantFact();
  const refusal = useRefusal("trader", "Saving a memory");
  return (
    <Card
      id={id}
      title="Remember this about you"
      confirm="Remember"
      done="Saved. It is on the Memory page, where you can delete it."
      blocked={refusal && <p>{refusal}</p>}
      busy={save.isPending}
      error={save.error && `It is not saved. ${errorMessage(save.error)}`}
      onConfirm={() => save.mutate(proposal.fact, { onSuccess: () => answerProposal(id, "done") })}
    >
      <p className="break-words">{proposal.fact}</p>
    </Card>
  );
}
