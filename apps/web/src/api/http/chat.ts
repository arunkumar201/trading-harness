import { ApiError, type CallOptions, isAbort } from "../client";
import type { ChatEvent } from "../types";
import { chatEvent } from "./chat-shapes";
import { decoded, parseJson } from "./errors";
import { readSse } from "./sse";
import type { Transport } from "./transport";

const CUT_SHORT = "The answer stopped before it was finished. Try again.";

/**
 * Rejects when the chat can't start. Once events flow, a problem arrives as an `error` event, so the
 * part of the answer already shown stays. The last event is always `done` or `error`.
 */
export async function* streamChat(
  transport: Transport,
  { conversation_id, message }: { conversation_id: string | null; message: string },
  { signal }: CallOptions = {},
): AsyncGenerator<ChatEvent, void, undefined> {
  const body = await transport.stream("/api/v1/chat", {
    method: "POST",
    body: { conversation_id, message },
    signal,
  });
  try {
    for await (const { event: type, data } of readSse(body, { signal })) {
      const json = parseJson(data, 200);
      const event = decoded(() => chatEvent(type, json), 200);
      if (!event) continue;
      yield event;
      if (event.type === "done" || event.type === "error") return;
    }
  } catch (error) {
    if (isAbort(error)) throw error;
    yield { type: "error", message: error instanceof ApiError ? error.message : CUT_SHORT };
    return;
  }
  yield { type: "error", message: CUT_SHORT };
}
