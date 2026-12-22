import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { QuoteStreamHandlers } from "@/api/client";
import { fakeApi, makeQuote, SAMPLE_META } from "@/test/render";

import { LiveFeed } from "./feed";
import { QuoteStore } from "./quote-store";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

it("forgets the price of a symbol that nobody watches any more", () => {
  let handlers: QuoteStreamHandlers | undefined;
  const api = fakeApi({
    streamQuotes: (_, next) => {
      handlers = next;
      return () => {};
    },
  });
  const feed = new LiveFeed(api, new QuoteStore((run) => run()));
  feed.watch(["TCS"]);
  const stop = feed.watch(["ITC"]);
  vi.advanceTimersByTime(100);
  handlers?.onQuotes({ quotes: [makeQuote("TCS", 100), makeQuote("ITC", 105)], meta: SAMPLE_META });
  stop();
  vi.advanceTimersByTime(100);
  expect(feed.quotes.get("TCS")?.last).toBe(100);
  expect(feed.quotes.get("ITC")).toBeUndefined();
});
