import { expect, it } from "vitest";

import { formatAge, formatInr, formatInrWhole, formatPrice, formatSignedInr } from "./format";

it.each([
  ["0.01", "₹0.01"],
  ["0", "₹0.00"],
  ["-0.05", "-₹0.05"],
  ["1234.5", "₹1,234.50"],
  ["100000000.01", "₹10,00,00,000.01"],
  // As a number this one would end in .00 or .02: only the text has its last digit.
  ["9007199254740993.01", "₹9,00,71,99,25,47,40,993.01"],
  ["-9007199254740993.01", "-₹9,00,71,99,25,47,40,993.01"],
])("shows the amount %s as %s", (amount, shown) => {
  expect(formatInr(amount)).toBe(shown);
  expect(formatPrice(amount)).toBe(shown.replace("₹", ""));
});

it("gives a gain, a loss and nothing their signs", () => {
  expect(["100000000.01", "-100000000.01", "0.00", "-0.00"].map(formatSignedInr)).toEqual([
    "+₹10,00,00,000.01",
    "-₹10,00,00,000.01",
    "₹0.00",
    "₹0.00",
  ]);
});

it("rounds text and numbers alike, and shows a dash for what is no amount", () => {
  expect(formatInr("1.005")).toBe("₹1.01");
  expect(formatInrWhole("99.5")).toBe(formatInrWhole(99.5));
  expect(formatInr(1234.5)).toBe("₹1,234.50");
  for (const nothing of ["", "ten", "NaN", "1e5", null, undefined, Number.NaN]) {
    expect(formatInr(nothing)).toBe("–");
  }
});

it("rounds ages down to one unit", () => {
  expect([0, 12_900, 60_000, 7_300_000, 86_400_000, 200_000_000].map(formatAge)).toEqual([
    "0 s",
    "12 s",
    "1 min",
    "2 h",
    "1 day",
    "2 days",
  ]);
});
