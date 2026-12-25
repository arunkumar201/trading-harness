import { expect, it } from "vitest";

import type { OrderView } from "@/api/types";

import { outcomeText, sessionText } from "./order-words";

const waiting = (order_type: OrderView["order_type"]) =>
  outcomeText({ status: "OPEN", order_type } as OrderView);

it("says what a waiting order waits for", () => {
  expect(waiting("MARKET")).toMatch(/at the next session's close or later/);
  expect(waiting("LIMIT")).toMatch(/when its price comes/);
  expect(waiting("SL-M")).toMatch(/when its price comes/);
});

it("says that a sample price fills a waiting order", () => {
  const order = { status: "OPEN", order_type: "MARKET", fills_in: "PRACTICE" } as OrderView;
  expect(outcomeText(order)).toMatch(/at the next sample price/);
});

it("names the session of an order, and marks sample prices", () => {
  const on = "2026-12-24";
  expect(sessionText({ fills_in: "PRACTICE", fills_on: on, synthetic: true })).toBe(
    "Sample practice session of 24 Dec 2026",
  );
  expect(sessionText({ fills_in: "DAY", fills_on: on, synthetic: true })).toBe(
    "During the day, 24 Dec 2026, sample prices",
  );
  expect(sessionText({ fills_in: "CLOSE", fills_on: on, synthetic: false })).toBe(
    "Close of 24 Dec 2026",
  );
  expect(sessionText({ fills_in: null, fills_on: null })).toBeNull();
});
