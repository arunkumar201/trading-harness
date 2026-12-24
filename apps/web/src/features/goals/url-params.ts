import { createParser, parseAsStringLiteral, useQueryStates } from "nuqs";
import { useCallback } from "react";

/** Only ids go in the address, never a word of a goal. The backend opens one for its owner alone. */
const parseAsId = createParser({
  parse: (text) => (/^[A-Za-z0-9_-]{1,64}$/.test(text) ? text : null),
  serialize: String,
});

/** Shares `view` with the assistant, so only one of them has the window. */
const PARAMS = { view: parseAsStringLiteral(["goals"]), goal: parseAsId, report: parseAsId };

/** Whether the goals have the whole window, and which goal and report are open. */
export function useGoalsView() {
  const [{ view, goal, report }, set] = useQueryStates(PARAMS, { history: "push" });
  return {
    isOpen: view === "goals",
    goal,
    report,
    open: useCallback(() => void set({ view: "goals" }), [set]),
    close: useCallback(() => void set({ view: null, goal: null, report: null }), [set]),
    /** Null shows the form for a new one. */
    openGoal: useCallback((id: string | null) => void set({ goal: id, report: null }), [set]),
    openReport: useCallback((id: string | null) => void set({ report: id }), [set]),
  };
}
