import type { DataMeta } from "../types";

/** A stand-in for `fetch` in tests. Like the real one, it stops when its signal aborts. */

export const META: DataMeta = {
  source: "NSE",
  as_of: "2026-12-21",
  adjusted: true,
  synthetic: false,
  issues: [],
};

export interface Call {
  method: string;
  path: string;
  body: unknown;
  init: RequestInit;
}

type Reply = Response | Error | "hang";
type Route = (call: Call) => Reply | Promise<Reply>;

const stopped = () => new DOMException("stopped", "AbortError");

export function fakeBackend(route: Route) {
  const calls: Call[] = [];
  const fake = async (input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> => {
    const path = input as string;
    const sent = typeof init.body === "string" ? (JSON.parse(init.body) as unknown) : undefined;
    const call: Call = { method: init.method ?? "GET", path, body: sent, init };
    calls.push(call);
    if (init.signal?.aborted) throw stopped();
    const reply = await route(call);
    if (reply instanceof Error) throw reply;
    if (reply !== "hang") return reply;
    return new Promise((_, reject) => {
      if (init.signal?.aborted) reject(stopped());
      init.signal?.addEventListener("abort", () => reject(stopped()), { once: true });
    });
  };
  return { fetch: fake as typeof fetch, calls, paths: () => calls.map(({ path }) => path) };
}

export const json = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

export const notFound = (): Response =>
  json({ error: { code: "not_found", message: "Not found" } }, 404);

export function eventStream() {
  const encoder = new TextEncoder();
  let control: ReadableStreamDefaultController<Uint8Array> | undefined;
  const state = { cancelled: false };
  const body = new ReadableStream<Uint8Array>({
    start: (controller) => void (control = controller),
    cancel: () => void (state.cancelled = true),
  });
  return {
    state,
    response: new Response(body, { headers: { "Content-Type": "text/event-stream" } }),
    raw: (part: string) => control?.enqueue(encoder.encode(part)),
    send: (event: string, data: unknown) =>
      control?.enqueue(encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)),
    end: () => control?.close(),
    fail: () => control?.error(new TypeError("network error")),
  };
}

/** Daily bars from closes, one per calendar day, the last on `lastDay`. */
export function dailyBars(symbol: string, closes: number[], lastDay = "2026-12-21") {
  const end = Date.parse(lastDay);
  const bars = closes.map((close, i) => ({
    date: new Date(end - (closes.length - 1 - i) * 86_400_000).toISOString().slice(0, 10),
    open: close - 1,
    high: close + 2,
    low: close - 2,
    close,
    volume: 1000 + i,
  }));
  return { symbol, bars, meta: META };
}

/** The symbol in a bars path. */
export const symbolOf = (path: string): string =>
  decodeURIComponent(/\/bars\/([^?]+)/.exec(path)?.[1] ?? "");
