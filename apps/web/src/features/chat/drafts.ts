import { create } from "zustand";
import { persist } from "zustand/middleware";

import { ApiError, errorMessage } from "@/api/client";
import { keys } from "@/api/queries";
import type { OrderDraft, OrderView } from "@/api/types";
import { belongsToPerson, keptForTab } from "@/lib/belongings";

import type { Backend } from "./run";

export type DraftState = (
  | { kind: "sending" | "expired" | "changed" | "dismissed" }
  /** The backend has no open draft with this id. It may have become an order before. */
  | { kind: "gone" }
  | { kind: "answered"; order: OrderView }
  /** Not placed, as far as this page knows. The person can confirm again. */
  | { kind: "failed"; message: string }
) & {
  /** A press got no clear answer, so an order may exist all the same. */
  unclear: boolean;
};

interface Drafts {
  /** By draft id. A draft that nobody has acted on here is missing. */
  drafts: Record<string, DraftState>;
}

const CUT_OFF: DraftState = {
  kind: "failed",
  message: "The page was closed before an answer came.",
  unclear: true,
};

/**
 * Outside React, so a press counts once even when its panel closes. Kept for as long as the tab is
 * open, because the backend can't tell what became of a draft when an old chat is opened again.
 */
export const useDrafts = create<Drafts>()(
  persist((): Drafts => ({ drafts: {} }), {
    name: "harness.chat.drafts",
    version: 1,
    storage: keptForTab(),
    partialize: ({ drafts }) => ({
      drafts: Object.fromEntries(
        Object.entries(drafts).map(([id, state]) => [
          id,
          state.kind === "sending" ? CUT_OFF : state,
        ]),
      ),
    }),
  }),
);
belongsToPerson(useDrafts);

const setDraft = (id: string, state: DraftState) =>
  useDrafts.setState(({ drafts }) => ({ drafts: { ...drafts, [id]: state } }));

/** Call it only for a person's press. A second press while the first is on its way does nothing. */
export async function confirmDraft(
  { api, queries }: Backend,
  { id, draft_hash }: Pick<OrderDraft, "id" | "draft_hash">,
): Promise<void> {
  const before = useDrafts.getState().drafts[id];
  if (before && before.kind !== "failed") return;
  const unclear = before?.unclear ?? false;
  setDraft(id, { kind: "sending", unclear });
  try {
    setDraft(id, {
      kind: "answered",
      order: await api.confirmDraft(id, draft_hash),
      unclear: false,
    });
  } catch (error) {
    setDraft(id, failure(error, unclear));
  }
  void queries.invalidateQueries({ queryKey: keys.account });
}

/** Answers with a 503 after which `docs/contract.md` promises that nothing was changed. */
const NOTHING_CHANGED = new Set(["unavailable", "core_unavailable", "not_writer"]);

function failure(error: unknown, unclear: boolean): DraftState {
  const status = error instanceof ApiError ? error.status : 0;
  if (error instanceof ApiError && error.code === "draft_dismissed") {
    return { kind: "dismissed", unclear };
  }
  if (error instanceof ApiError && error.code === "draft_changed") {
    return { kind: "changed", unclear };
  }
  if (status === 410) return { kind: "expired", unclear };
  if (status === 404 || status === 409) return { kind: "gone", unclear };
  const refused =
    (status >= 400 && status < 500 && status !== 408) ||
    (error instanceof ApiError && NOTHING_CHANGED.has(error.code));
  return { kind: "failed", message: errorMessage(error), unclear: unclear || !refused };
}

/** Hides the card and tells the backend to throw the draft away. */
export function dismissDraft({ api, queries }: Backend, id: string): void {
  const before = useDrafts.getState().drafts[id];
  if (before && before.kind !== "failed") return;
  setDraft(id, { kind: "dismissed", unclear: before?.unclear ?? false });
  // If this is lost the draft still expires by itself, and this page no longer offers it.
  api.dismissDraft(id).catch((error: unknown) => {
    // Confirmed somewhere else, for example in another tab: an order exists.
    if (!(error instanceof ApiError && error.status === 409)) return;
    setDraft(id, { kind: "gone", unclear: true });
    void queries.invalidateQueries({ queryKey: keys.account });
  });
}
