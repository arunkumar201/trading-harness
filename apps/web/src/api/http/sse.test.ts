import { describe, expect, it } from "vitest";

import { isAbort } from "../client";
import { eventStream } from "./fake-backend";
import { readSse, type SseMessage, SseParser } from "./sse";

const bytes = (value: string) => new TextEncoder().encode(value);

/** Repeatable random numbers, so a failure can be run again. */
function random(seed: number) {
  let state = seed;
  return () => {
    state = (state * 1_103_515_245 + 12_345) % 2_147_483_648;
    return state / 2_147_483_648;
  };
}

function parseInPieces(source: Uint8Array, next: () => number, longest: number): SseMessage[] {
  const parser = new SseParser();
  const out: SseMessage[] = [];
  let at = 0;
  while (at < source.length) {
    const size = Math.floor(next() * (longest + 1));
    out.push(...parser.push(source.slice(at, at + size)));
    at += size;
  }
  return out;
}

const parse = (source: string) => new SseParser().push(bytes(source));

describe("SseParser", () => {
  it("reads events, ids, comments and data over several lines", () => {
    expect(
      parse(
        ": hello\nid: 7\nevent: token\ndata: one\ndata:two\ndata:  three\nretry: 10\n\ndata\n\n",
      ),
    ).toEqual([
      { event: "token", data: "one\ntwo\n three", id: "7" },
      { event: "message", data: "", id: "7" },
    ]);
  });

  it("skips an event with no data, and does not carry its type over", () => {
    expect(parse("event: ping\n\ndata: x\n\n")).toEqual([{ event: "message", data: "x", id: "" }]);
  });

  it("ignores an id with a null character and never returns an unfinished event", () => {
    expect(parse("id: 1\nid: 2\0\ndata: a\n\ndata: cut")).toEqual([
      { event: "message", data: "a", id: "1" },
    ]);
  });

  it("strips a byte order mark at the start only", () => {
    expect(parse("\uFEFFdata: a\n\ndata: \uFEFFb\n\n").map(({ data }) => data)).toEqual([
      "a",
      "\uFEFFb",
    ]);
  });

  it("gives the same events however the bytes are cut", () => {
    const lines = [
      "\uFEFF: comment",
      "id: 1",
      "event: token",
      'data: {"text":"₹1,234 नमस्ते 📈"}',
      "",
      "",
      "event: tool_end",
      "data: first",
      "data: दूसरा 🚀",
      "data:",
      "",
      "id",
      "data: a:b: c",
      "",
      "event: done",
      "data: {}",
      "",
      "data: never finished",
    ];
    const expected = parse(lines.join("\n"));
    expect(expected).toHaveLength(4);
    const ends = ["\n", "\r\n", "\r"];
    for (let seed = 1; seed <= 600; seed++) {
      const next = random(seed);
      const mixed = seed % 4 === 3;
      // A lone CR followed by an LF would read as one line end, so mixing leaves CR out.
      const end = () => (mixed ? ends[Math.floor(next() * 2)] : ends[seed % 4]) ?? "\n";
      const source = bytes(lines.map((line) => line + end()).join(""));
      const whole = new SseParser().push(source);
      expect(whole.slice(0, 4)).toEqual(expected);
      expect(parseInPieces(source, next, 1 + (seed % 9)), `seed ${seed}`).toEqual(whole);
    }
  });
});

describe("readSse", () => {
  it("closes the stream when the reader leaves early", async () => {
    const stream = eventStream();
    stream.send("a", 1);
    stream.send("b", 2);
    for await (const { event } of readSse(stream.response.body as ReadableStream<Uint8Array>)) {
      expect(event).toBe("a");
      break;
    }
    expect(stream.state.cancelled).toBe(true);
  });

  it("stops with an AbortError while waiting for bytes", async () => {
    const stream = eventStream();
    const controller = new AbortController();
    const events = readSse(stream.response.body as ReadableStream<Uint8Array>, controller);
    const next = events.next();
    controller.abort();
    await expect(next).rejects.toSatisfy(isAbort);
    expect(stream.state.cancelled).toBe(true);
  });
});
