import { expect, it, vi } from "vitest";

import { makeQuote } from "@/test/render";

import { QuoteStore } from "./quote-store";

it("draws thousands of changes once a frame, and wakes only who shows the symbol", () => {
  const frames: (() => void)[] = [];
  const store = new QuoteStore((run) => frames.push(run));
  const tcs = vi.fn();
  const itc = vi.fn();
  store.subscribe("TCS", tcs);
  store.subscribe("ITC", itc);
  for (let i = 1; i <= 2000; i++) store.push([makeQuote("TCS", 100 + i, { time: i })]);
  expect(tcs).not.toHaveBeenCalled();
  expect(frames).toHaveLength(1);
  frames[0]?.();
  expect(tcs).toHaveBeenCalledOnce();
  expect(itc).not.toHaveBeenCalled();
  expect(store.get("TCS")?.last).toBe(2100);
  store.push([makeQuote("TCS", 5, { time: 2001 })]);
  expect(frames).toHaveLength(2);
});
