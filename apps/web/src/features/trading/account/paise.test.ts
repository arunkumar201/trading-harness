import { expect, it } from "vitest";

import { percentOf, toPaise } from "./paise";

it.each([
  ["100000000.01", 10_000_000_001],
  ["0.005", 1],
  ["0.0049", 0],
  ["-12.345", -1235],
  ["-0.001", 0],
  ["7", 700],
  ["7.1", 710],
])("reads %s as %d paise", (text, paise) => {
  expect(toPaise(text)).toBe(paise);
});

it("loses nothing over many live prices, where numbers would", () => {
  const sum = Array.from({ length: 1000 }, () => toPaise(0.1)).reduce((a, b) => a + b, 0);
  expect(sum).toBe(10_000);
  expect(toPaise(-0.29)).toBe(-29);
});

it("has no percentage of nothing", () => {
  expect(percentOf(1, 0)).toBeNull();
  expect(toPaise("no money")).toBeNaN();
});
