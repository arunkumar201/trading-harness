import { expect, it } from "vitest";

import { makeQuote } from "@/test/render";

import {
  firedText,
  isMet,
  measure,
  parseLevel,
  ruleText,
  whyNotNow,
  type Condition,
} from "./conditions";

const rule = (condition: Condition, level: number) => ({ symbol: "TCS", condition, level });

it.each([
  ["price_above", 105, 105, false],
  ["price_above", 105, 105.05, true],
  ["price_below", 95, 95, false],
  ["price_below", 95, 94.95, true],
  // The day before closed at 100, so the price is also the change plus 100.
  ["change_above", 2, 102, false],
  ["change_above", 2, 102.1, true],
  ["change_below", -2, 98, false],
  ["change_below", -2, 97.9, true],
] as const)("%s %d at %d is %s", (condition, level, last, expected) => {
  expect(isMet(rule(condition, level), makeQuote("TCS", last))).toBe(expected);
});

it("is never met without a quote or a close of the day before", () => {
  expect(isMet(rule("price_below", 95), undefined)).toBe(false);
  expect(isMet(rule("change_above", 1), makeQuote("TCS", 200, { prev_close: 0 }))).toBe(false);
});

it("refuses a rule that is already true or can't be checked", () => {
  expect(whyNotNow(rule("price_above", 90), makeQuote("TCS", 100))).toMatch(
    /already true.*₹100\.00/,
  );
  expect(whyNotNow(rule("price_above", 100), makeQuote("TCS", 100))).toBeNull();
  expect(whyNotNow(rule("price_above", 90), undefined)).toMatch(/no live price for TCS/);
});

it("reads levels as people type them", () => {
  expect(parseLevel("price_above", "1,300.50")).toBe(1300.5);
  expect(parseLevel("price_above", "0")).toBeNull();
  expect(parseLevel("change_below", "-1.5%")).toBe(-1.5);
  expect(parseLevel("change_below", "")).toBeNull();
});

it("says what a rule means", () => {
  expect(ruleText(rule("price_above", 1300))).toBe("Price goes above ₹1,300.00");
  expect(firedText(rule("change_below", -2))).toBe("TCS day change went below -2.00%");
});

it("reads a day change as it is shown, so its own start value can be set", () => {
  // +0.7841%, which every panel shows as +0.78%.
  const quote = makeQuote("TCS", 109.25, { prev_close: 108.4 });
  expect(measure("change_above", quote)).toBe(0.78);
  expect(whyNotNow(rule("change_above", 0.78), quote)).toBeNull();
  expect(whyNotNow(rule("change_above", 0.77), quote)).toMatch(/already true/);
});

it("says which exchange a BSE stock is on, as other panels do", () => {
  const bse = { ...rule("price_above", 90), symbol: "BSE:TCS" };
  expect(firedText(bse)).toBe("TCS BSE went above ₹90.00");
  expect(whyNotNow(bse, undefined)).toMatch(/no live price for TCS BSE/);
});
