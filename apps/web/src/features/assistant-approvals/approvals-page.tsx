import { useState } from "react";

import { usePaperDrafts } from "@/api/queries";
import type { DraftList, OrderDraft } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { DraftCard, useAssistantView, useDrafts, useLeaveForPanels } from "@/features/chat";

/** Every order the assistant drafted that still waits for the person's own press. */
export function ApprovalsPage() {
  const { data, error, refetch } = usePaperDrafts();
  // "Ask again" on a card leads to the chat.
  useLeaveForPanels(useAssistantView().close);
  const drafts = useKeptDrafts(data);

  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading what waits for you" />
    );
  }
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto grid max-w-2xl gap-4 p-4 sm:p-6">
        <div className="grid gap-1">
          <h2 className="text-lg font-semibold">Approvals</h2>
          <p className="text-muted-foreground">
            Paper orders the assistant drafted. Nothing is placed until you confirm it, and a draft
            lasts five minutes.
          </p>
        </div>
        {error && <ErrorState error={error} onRetry={() => void refetch()} />}
        {drafts.length === 0 ? (
          <EmptyState title="Nothing is waiting for you">
            Ask the assistant for an order, such as /buy TCS 1, and it shows here.
          </EmptyState>
        ) : (
          drafts.map((draft) => (
            <DraftCard key={draft.id} draft={draft} synthetic={data.synthetic} />
          ))
        )}
      </div>
    </div>
  );
}

/** The list, plus what was answered on this visit, so a card keeps saying how it ended. */
function useKeptDrafts(data: DraftList | undefined): OrderDraft[] {
  const acted = useDrafts((state) => state.drafts);
  const [kept, setKept] = useState<{ data?: DraftList; drafts: OrderDraft[] }>({ drafts: [] });
  if (data && kept.data !== data) {
    const answered = kept.drafts.filter(
      (old) => acted[old.id] && !data.drafts.some(({ id }) => id === old.id),
    );
    // Newest first, as the list comes, so an answered card stays where it was.
    const drafts = [...data.drafts, ...answered].sort((a, b) =>
      b.expires_at.localeCompare(a.expires_at),
    );
    setKept({ data, drafts });
  }
  return kept.drafts;
}
