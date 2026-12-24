import { createParser, parseAsStringLiteral, useQueryState } from "nuqs";
import { useCallback } from "react";

/**
 * Only the id of a chat goes in the address, never a word of it. The backend opens it for the person
 * who wrote it and for nobody else.
 */
export const CHAT_PARAM = createParser({
  parse: (text) => (/^[A-Za-z0-9_-]{1,64}$/.test(text) ? text : null),
  serialize: String,
});

const VIEW_PARAM = parseAsStringLiteral(["assistant"]);

/** Whether the assistant has the whole window, and how to open and close it. A step in the history. */
export function useAssistantView() {
  const [view, setView] = useQueryState("view", VIEW_PARAM.withOptions({ history: "push" }));
  return {
    isOpen: view === "assistant",
    open: useCallback(() => void setView("assistant"), [setView]),
    close: useCallback(() => void setView(null), [setView]),
  };
}
