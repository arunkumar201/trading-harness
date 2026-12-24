import { createParser, parseAsStringLiteral, useQueryStates } from "nuqs";
import { useCallback } from "react";

/**
 * Only the id of a chat goes in the address, never a word of it. The backend opens it for the person
 * who wrote it and for nobody else.
 */
export const CHAT_PARAM = createParser({
  parse: (text) => (/^[A-Za-z0-9_-]{1,64}$/.test(text) ? text : null),
  serialize: String,
});

/** Shares `view` with the goals, so only one of them has the window. */
const VIEW_PARAMS = {
  view: parseAsStringLiteral(["assistant"]),
  page: parseAsStringLiteral(["instructions", "tools", "skills", "memory", "approvals"]),
};

/** Whether the assistant has the whole window, and which of its pages. A step in the history. */
export function useAssistantView() {
  const [{ view, page }, set] = useQueryStates(VIEW_PARAMS, { history: "push" });
  const isOpen = view === "assistant";
  return {
    isOpen,
    page: isOpen ? page : null,
    open: useCallback(() => void set({ view: "assistant", page: null }), [set]),
    openInstructions: useCallback(
      () => void set({ view: "assistant", page: "instructions" }),
      [set],
    ),
    openTools: useCallback(() => void set({ view: "assistant", page: "tools" }), [set]),
    openSkills: useCallback(() => void set({ view: "assistant", page: "skills" }), [set]),
    openMemory: useCallback(() => void set({ view: "assistant", page: "memory" }), [set]),
    openApprovals: useCallback(() => void set({ view: "assistant", page: "approvals" }), [set]),
    close: useCallback(() => void set({ view: null, page: null }), [set]),
  };
}
