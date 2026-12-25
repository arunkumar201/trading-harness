import { create } from "zustand";
import { persist } from "zustand/middleware";

import { list, number, object, oneOf, record, text, type Decode } from "@/api/http/decode";
import { belongsToPerson, keptForTab } from "@/lib/belongings";
import type { NewAlert } from "@/api/types";

/** A change that the chat suggests. Nothing has happened until the person presses the button. */
export type Proposal =
  | { kind: "alert"; symbol: string; alert: NewAlert }
  | { kind: "watchlist"; action: "add" | "remove"; symbols: string[] }
  | { kind: "memory"; fact: string };

const price = object<Extract<NewAlert["trigger"], { kind: "price_level" }>>({
  kind: oneOf(["price_level"]),
  side: oneOf(["above", "below"]),
  level: number,
});
const move = object<Extract<NewAlert["trigger"], { kind: "percent_move" }>>({
  kind: oneOf(["percent_move"]),
  direction: oneOf(["up", "down", "either"]),
  pct: number,
});
const trigger: Decode<NewAlert["trigger"]> = (value, path) =>
  record(value, path)["kind"] === "price_level" ? price(value, path) : move(value, path);

const alert = object<Extract<Proposal, { kind: "alert" }>>({
  kind: oneOf(["alert"]),
  symbol: text,
  alert: object<NewAlert>({ name: text, instrument_id: text, trigger }),
});
const watchlist = object<Extract<Proposal, { kind: "watchlist" }>>({
  kind: oneOf(["watchlist"]),
  action: oneOf(["add", "remove"]),
  symbols: list(text),
});

const memory = object<Extract<Proposal, { kind: "memory" }>>({
  kind: oneOf(["memory"]),
  fact: text,
});
const BY_KIND: Record<string, Decode<Proposal>> = { alert, watchlist, memory };

/** Null for anything this version can't show exactly, because then nobody could agree to it. */
export function readProposal(value: unknown): Proposal | null {
  try {
    const kind = String(record(value, "proposal")["kind"]);
    return BY_KIND[kind]?.(value, "proposal") ?? null;
  } catch {
    return null;
  }
}

type Answer = "done" | "dismissed";

/** By the id of the step. Kept while the tab is open, so a reload doesn't offer it a second time. */
export const useProposals = create<{ answers: Record<string, Answer> }>()(
  persist((): { answers: Record<string, Answer> } => ({ answers: {} }), {
    name: "harness.chat.proposals",
    version: 1,
    storage: keptForTab(),
  }),
);
belongsToPerson(useProposals);

export const answerProposal = (id: string, answer: Answer) =>
  useProposals.setState(({ answers }) => ({ answers: { ...answers, [id]: answer } }));
