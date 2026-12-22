import { afterEach, describe, expect, it, vi } from "vitest";

import { isAbort } from "../client";
import type { ChatEvent } from "../types";
import { eventStream, fakeBackend, json } from "./fake-backend";
import { createHttpApi } from "./index";

const request = { conversation_id: null, message: "hi" };

function setup(reply: Response | Error | "hang") {
  const backend = fakeBackend(() => reply);
  return { ...backend, api: createHttpApi({ fetch: backend.fetch }) };
}

async function collect(events: AsyncIterable<ChatEvent>): Promise<ChatEvent[]> {
  const out: ChatEvent[] = [];
  for await (const event of events) out.push(event);
  return out;
}

describe("streamChat", () => {
  afterEach(() => void vi.useRealTimers());

  it("gives every event in order and stops at done", async () => {
    const stream = eventStream();
    const result = { summary: "s", data: { a: 1 }, source: "NSE", as_of: null, synthetic: false };
    stream.send("conversation", { id: "c1" });
    stream.send("token", { text: "₹" });
    stream.send("tool_start", { call_id: "1", name: "quote", arguments: { symbol: "TCS" } });
    stream.send("tool_end", { call_id: "1", name: "quote", ok: true, result });
    stream.send("tool_end", { call_id: "2", name: "news", ok: false, error: "No key" });
    stream.send("thinking", { anything: true });
    stream.send("done", { message_id: "m1" });
    stream.send("token", { text: "late" });
    const { api, calls } = setup(stream.response);
    expect(await collect(api.streamChat(request))).toEqual([
      { type: "conversation", id: "c1" },
      { type: "token", text: "₹" },
      { type: "tool_start", call_id: "1", name: "quote", arguments: { symbol: "TCS" } },
      { type: "tool_end", call_id: "1", name: "quote", ok: true, result },
      { type: "tool_end", call_id: "2", name: "news", ok: false, error: "No key" },
      { type: "done", message_id: "m1" },
    ]);
    expect(calls[0]).toMatchObject({ method: "POST", path: "/api/v1/chat", body: request });
    expect(stream.state.cancelled).toBe(true);
  });

  it.each(["end", "fail"] as const)("says so when the stream breaks off (%s)", async (how) => {
    const stream = eventStream();
    const { api } = setup(stream.response);
    const events = api.streamChat(request)[Symbol.asyncIterator]();
    stream.send("token", { text: "par" });
    expect((await events.next()).value).toEqual({ type: "token", text: "par" });
    stream[how]();
    expect((await events.next()).value).toEqual({
      type: "error",
      message: expect.stringMatching(/stopped before it was finished/),
    });
    expect((await events.next()).done).toBe(true);
  });

  it("turns an unreadable event into an error event", async () => {
    const stream = eventStream();
    stream.raw("event: token\ndata: {oops\n\n");
    const { api } = setup(stream.response);
    expect(await collect(api.streamChat(request))).toEqual([
      { type: "error", message: expect.stringMatching(/can't read/) },
    ]);
  });

  it("ends an answer from a dead connection, but not a slow one", async () => {
    vi.useFakeTimers();
    const stream = eventStream();
    const events = setup(stream.response).api.streamChat(request)[Symbol.asyncIterator]();
    const ended = vi.fn();
    const next = events.next();
    void next.then(ended);
    for (let i = 0; i < 6; i++) {
      await vi.advanceTimersByTimeAsync(15_000);
      stream.raw(": still working\n\n");
    }
    await vi.advanceTimersByTimeAsync(45_000);
    expect(ended).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(20_000);
    expect((await next).value).toMatchObject({ type: "error" });
    expect(stream.state.cancelled).toBe(true);
    expect((await events.next()).done).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("rejects when the chat can't start", async () => {
    const refused = setup(json({}, 401));
    await expect(collect(refused.api.streamChat(request))).rejects.toMatchObject({
      code: "unauthorized",
    });
    const page = setup(json({ hello: 1 }));
    await expect(collect(page.api.streamChat(request))).rejects.toMatchObject({
      code: "bad_response",
    });
    const down = setup(new TypeError("down"));
    await expect(collect(down.api.streamChat(request))).rejects.toMatchObject({
      code: "unreachable",
    });
  });

  it("stops with an AbortError, before and during the answer", async () => {
    const waiting = new AbortController();
    const start = collect(setup("hang").api.streamChat(request, waiting));
    waiting.abort();
    await expect(start).rejects.toSatisfy(isAbort);

    const stream = eventStream();
    const reading = new AbortController();
    const events = setup(stream.response).api.streamChat(request, reading)[Symbol.asyncIterator]();
    stream.send("token", { text: "a" });
    await events.next();
    const next = events.next();
    reading.abort();
    await expect(next).rejects.toSatisfy(isAbort);
    expect(stream.state.cancelled).toBe(true);
  });
});
