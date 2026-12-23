import { expect, it } from "vitest";

import type { OrderView } from "@/api/types";

import { outcomeText } from "./order-words";

const waiting = (order_type: OrderView["order_type"]) =>
  outcomeText({ status: "OPEN", order_type } as OrderView);

it("says what a waiting order waits for", () => {
  expect(waiting("MARKET")).toMatch(/at the next session's close or later/);
  expect(waiting("LIMIT")).toMatch(/when its price comes/);
  expect(waiting("SL-M")).toMatch(/when its price comes/);
});
