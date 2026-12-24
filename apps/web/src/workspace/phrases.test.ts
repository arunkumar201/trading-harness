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

it("says what a press will do", () => {
  const titleOf = (text: string) => {
    const phrase = read(text);
    return phrase && phraseTitle(phrase);
  };
  expect(titleOf("sell INFY 5 limit 1500")).toBe("Fill the ticket: Sell 5 INFY, limit ₹1,500.00");
  expect(titleOf("alert TCS below 90")).toBe("Fill in an alert: TCS below ₹90.00");
});
