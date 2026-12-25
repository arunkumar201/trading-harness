import { useMemo } from "react";

import type { ChatToolCall } from "@/api/types";

import { Message } from "./message";
import { fromSaved } from "./store";

const noRetry = () => {};

/** An answer that was written elsewhere, such as the report of a goal, with its steps and cards. */
export function SavedAnswer({
  id,
  text,
  steps,
}: {
  id: string;
  text: string;
  steps: ChatToolCall[];
}) {
  const message = useMemo(
    () => fromSaved({ id, role: "assistant", content: text, tool_calls: steps, created_at: "" }),
    [id, text, steps],
  );
  return <Message message={message} isLast={false} onRetry={noRetry} />;
}
