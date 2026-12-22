import { abortError } from "./errors";

export interface SseMessage {
  event: string;
  data: string;
  /** The last id the server sent, on this message or an earlier one. */
  id: string;
}

/**
 * Server-sent events, following the WHATWG parsing rules. Feed it bytes in pieces of any size.
 * An event with no blank line after it is unfinished and is never returned.
 */
export class SseParser {
  private readonly decoder = new TextDecoder();
  private line = "";
  private afterCarriageReturn = false;
  private data: string[] = [];
  private event = "";
  private id = "";

  push(bytes: Uint8Array): SseMessage[] {
    let chunk = this.decoder.decode(bytes, { stream: true });
    const messages: SseMessage[] = [];
    if (!chunk) return messages;
    // The line already ended at the CR, so a CRLF cut in two must not count as a second line end.
    if (this.afterCarriageReturn && chunk.startsWith("\n")) chunk = chunk.slice(1);
    this.afterCarriageReturn = chunk ? chunk.endsWith("\r") : false;

    const lines = chunk.split(/\r\n|\r|\n/);
    const rest = lines.pop() ?? "";
    for (const part of lines) {
      const message = this.endLine(this.line + part);
      this.line = "";
      if (message) messages.push(message);
    }
    this.line += rest;
    return messages;
  }

  private endLine(line: string): SseMessage | null {
    if (line === "") return this.dispatch();
    const colon = line.indexOf(":");
    if (colon === 0) return null;
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "data") this.data.push(value);
    else if (field === "event") this.event = value;
    else if (field === "id" && !value.includes("\0")) this.id = value;
    return null;
  }

  private dispatch(): SseMessage | null {
    const { data, event, id } = this;
    this.data = [];
    this.event = "";
    return data.length ? { event: event || "message", data: data.join("\n"), id } : null;
  }
}

/** Reads events until the stream ends. Leaving the loop early, or aborting, closes the stream. */
export async function* readSse(
  body: ReadableStream<Uint8Array>,
  options: { signal?: AbortSignal | undefined; onBytes?: () => void } = {},
): AsyncGenerator<SseMessage, void, undefined> {
  const { signal, onBytes } = options;
  const reader = body.getReader();
  const parser = new SseParser();
  const close = () => void reader.cancel().catch(() => {});
  signal?.addEventListener("abort", close, { once: true });
  try {
    for (;;) {
      if (signal?.aborted) throw abortError();
      const { done, value } = await reader.read();
      if (signal?.aborted) throw abortError();
      if (done) return;
      onBytes?.();
      for (const message of parser.push(value)) {
        yield message;
        if (signal?.aborted) throw abortError();
      }
    }
  } catch (error) {
    if (signal?.aborted) throw abortError();
    throw error;
  } finally {
    signal?.removeEventListener("abort", close);
    close();
  }
}
