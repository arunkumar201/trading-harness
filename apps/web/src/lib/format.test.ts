import { expect, it } from "vitest";

import {
  formatAge,
  formatIn,
  formatInr,
  formatInrWhole,
  formatPrice,
  formatSignedInr,
  formatUnits,
} from "./format";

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

it("shows an amount in its own currency, and a part of a share", () => {
  expect(formatIn("USD", "1234567.5")).toBe("$1,234,567.50");
  expect(formatIn("INR", "1234567.5")).toBe("₹12,34,567.50");
  expect(formatIn("INR", "84.2575")).toBe("₹84.2575");
  expect(formatIn("INR", "-91650.00")).toBe("-₹91,650.00");
  expect(["148.80", "-58.75", "0.00"].map((v) => formatIn("USD", v, { signed: true }))).toEqual([
    "+$148.80",
    "-$58.75",
    "$0.00",
  ]);
  expect(formatIn("USD", "ten")).toBe("–");
  expect(["12", "-1", "0.125"].map(formatUnits)).toEqual(["12", "-1", "0.125"]);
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
