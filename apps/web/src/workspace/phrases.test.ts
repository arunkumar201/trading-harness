import { expect, it } from "vitest";

import { phraseTitle, readPhrase } from "./phrases";

const SYMBOLS = ["TCS", "INFY", "BSE:TCS", "M&M"];
const read = (text: string) => readPhrase(text, SYMBOLS);

it.each([
  ["buy TCS 10", { kind: "ticket", symbol: "TCS", side: "BUY", quantity: 10 }],
  ["Buy tcs", { kind: "ticket", symbol: "TCS", side: "BUY" }],
  ["buy tcs bse 2", { kind: "ticket", symbol: "BSE:TCS", side: "BUY", quantity: 2 }],
  [
    "sell INFY 5 limit 1,500.50",
    { kind: "ticket", symbol: "INFY", side: "SELL", quantity: 5, price: 1500.5 },
  ],
  ["alert M&M above 4200", { kind: "alert", symbol: "M&M", side: "above", level: 4200 }],
  ["research TCS", { kind: "research", symbol: "TCS" }],
  ["forecast BSE:TCS", { kind: "forecast", symbol: "BSE:TCS" }],
])("understands %s", (text, phrase) => {
  expect(read(text)).toEqual(phrase);
});

it.each(["buy", "buy NOSUCH 10", "buy TCS 0", "alert TCS above", "TCS", "please buy TCS 10", ""])(
  "leaves %s to the search",
  (text) => {
    expect(read(text)).toBeNull();
  },
);

const titleOf = (text: string) => {
  const phrase = read(text);
  return phrase && phraseTitle(phrase);
};

it("says what a press will do", () => {
  expect(titleOf("sell INFY 5 limit 1500")).toBe("Fill the ticket: Sell 5 INFY, limit ₹1,500.00");
  expect(titleOf("alert TCS below 90")).toBe("Fill in an alert: TCS below ₹90.00");
});

const us = (text: string) => readPhrase(text, [...SYMBOLS, "NYSE:HARBYLUX"]);

it("fills in an order for a US share in dollars, and offers nothing that is for Indian ones", () => {
  const order = us("buy harbylux nyse 10 at $49.50");
  expect(order).toEqual({
    kind: "ticket",
    symbol: "NYSE:HARBYLUX",
    side: "BUY",
    quantity: 10,
    price: 49.5,
  });
  expect(order && phraseTitle(order)).toBe("Fill the ticket: Buy 10 HARBYLUX NYSE, limit $49.50");
  for (const text of ["alert NYSE:HARBYLUX above 60", "forecast NYSE:HARBYLUX"]) {
    expect(us(text)).toBeNull();
  }
});
