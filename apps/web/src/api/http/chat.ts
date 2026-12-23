import { ApiError, type CallOptions } from "../client";
import type { ChatEvent, RequestBody } from "../types";
import { chatEvent } from "./chat-shapes";
import { abortError, decoded, parseJson } from "./errors";
import { readSse } from "./sse";
import type { Transport } from "./transport";

/** The backend sends a comment every 15 seconds, so a longer silence is a dead connection. */
const SILENCE_LIMIT_MS = 60_000;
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
  if (signal?.aborted) throw abortError();
  const connection = new AbortController();
  const close = () => connection.abort();
  signal?.addEventListener("abort", close, { once: true });
  let silence = setTimeout(close, SILENCE_LIMIT_MS);
  const onBytes = () => {
    clearTimeout(silence);
    silence = setTimeout(close, SILENCE_LIMIT_MS);
  };
  let started = false;
  try {
    const body = await transport.stream("/api/v1/chat", {
      method: "POST",
      body: { conversation_id, message } satisfies RequestBody<"ChatRequest">,
      signal: connection.signal,
    });
    started = true;
    const events = readSse(body, { signal: connection.signal, onBytes });
    for await (const { event: type, data } of events) {
      const json = parseJson(data, 200);
      const event = decoded(() => chatEvent(type, json), 200);
      if (!event) continue;
      yield event;
      if (event.type === "done" || event.type === "error") return;
    }
  } catch (error) {
    const silent = connection.signal.aborted;
    if (signal?.aborted || (!started && !silent)) throw error;
    yield { type: "error", message: error instanceof ApiError ? error.message : CUT_SHORT };
    return;
  } finally {
    clearTimeout(silence);
    signal?.removeEventListener("abort", close);
  }
  yield { type: "error", message: CUT_SHORT };
}
