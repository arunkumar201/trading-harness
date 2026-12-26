import { expect, it } from "vitest";

import {
  currencyName,
  currencySign,
  formatAge,
  formatCompact,
  formatDate,
  formatDateTime,
  formatIn,
  formatInr,
  formatInrWhole,
  formatMoney,
  formatOpening,
  formatPrice,
  formatPriceIn,
  formatSignedInr,
  formatTime,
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

it.each([
  ["INR", "₹1,00,000.00", "-₹1,00,000.00"],
  ["USD", "$100,000.00", "-$100,000.00"],
  ["usd", "$100,000.00", "-$100,000.00"],
  ["CAD", "CA$100,000.00", "-CA$100,000.00"],
  ["JPY", "¥100,000", "-¥100,000"],
  // A currency with no sign of its own, and codes that are no currency. The space never breaks a line.
  ["KWD", "KWD\u00a0100,000.000", "-KWD\u00a0100,000.000"],
  ["XYZ", "XYZ\u00a0100,000.00", "-XYZ\u00a0100,000.00"],
  ["XXX", "XXX\u00a0100,000.00", "-XXX\u00a0100,000.00"],
  ["USDT", "USDT\u00a0100,000.00", "-USDT\u00a0100,000.00"],
])("shows the same amount in %s as %s", (currency, gain, loss) => {
  expect(formatMoney(100_000, currency)).toBe(gain);
  expect(formatMoney("100000", currency)).toBe(gain);
  expect(formatMoney("-100000", currency)).toBe(loss);
});

it("never makes a number of an amount that is text", () => {
  expect(formatMoney("9007199254740993.01", "USD")).toBe("$9,007,199,254,740,993.01");
  expect(formatMoney("9007199254740993", "JPY")).toBe("¥9,007,199,254,740,993");
});

it("shows a dash for a missing amount in any currency", () => {
  for (const nothing of ["", "ten", "1e5", null, undefined, Number.NaN]) {
    expect(formatMoney(nothing, "USD")).toBe("–");
  }
});

it("shows money without its small unit, or always with its sign", () => {
  expect(formatMoney("1234.5", "USD", { whole: true })).toBe("$1,235");
  expect(formatMoney("1234.5", "USD", { signed: true })).toBe("+$1,234.50");
  expect(formatMoney("-1234.5", "USD", { signed: true })).toBe("-$1,234.50");
  expect(formatMoney("-0.4", "JPY", { signed: true })).toBe("¥0");
});

it("shortens in lakh and crore, or in thousand, million and billion", () => {
  const values = [999, 12_400, 1_240_000, -31_000_000, 2_500_000_000, null];
  expect(values.map((value) => formatCompact(value))).toEqual([
    "999",
    "12.4 K",
    "12.4 L",
    "-3.1 Cr",
    "250 Cr",
    "–",
  ]);
  expect(values.map((value) => formatCompact(value, "western"))).toEqual([
    "999",
    "12.4 K",
    "1.2 M",
    "-31 M",
    "2.5 B",
    "–",
  ]);
});

const NEW_YORK = "America/New_York";

it("shows a moment in India, and in another zone by the hour of that season", () => {
  const winter = "2026-12-22T15:30:00+05:30";
  const summer = "2026-07-22T15:30:00+05:30";
  expect(formatDateTime(winter)).toBe("22 Dec, 15:30");
  expect(formatDateTime(winter, { zone: NEW_YORK })).toBe("22 Dec, 05:00");
  expect(formatDateTime(summer, { zone: NEW_YORK })).toBe("22 Jul, 06:00");
  expect(formatTime(winter, { zone: NEW_YORK })).toBe("05:00:00");
  expect(formatDate("2026-12-22T02:00:00+05:30", { zone: NEW_YORK })).toBe("21 Dec 2026");
});

it("keeps a plain date on its own day in every zone", () => {
  for (const zone of [undefined, NEW_YORK, "Pacific/Auckland"]) {
    expect(formatDate("2026-12-22", { zone })).toBe("22 Dec 2026");
  }
});

it.each([
  [undefined, "15:30:00 IST", "15:30:00 IST"],
  [NEW_YORK, "05:00:00 EST", "06:00:00 EDT"],
  ["Europe/London", "10:00:00 GMT", "11:00:00 BST"],
  ["Asia/Tokyo", "19:00:00 GMT+9", "19:00:00 GMT+9"],
])("names the zone %s", (zone, winter, summer) => {
  expect(formatTime("2026-12-22T10:00:00Z", { zone, zoneName: true })).toBe(winter);
  expect(formatTime("2026-07-22T10:00:00Z", { zone, zoneName: true })).toBe(summer);
  expect(formatTime(null, { zone, zoneName: true })).toBe("–");
});

it("shows a rate in the decimals of its currency, up to four, and any code without a wrong sign", () => {
  expect(formatIn("JPY", "100000")).toBe("¥100,000");
  expect(formatIn("JPY", "147.3525")).toBe("¥147.3525");
  expect(formatIn("KWD", "-1.5")).toBe("-KWD\u00a01.500");
  expect(formatIn("USD", "9007199254740993.0125")).toBe("$9,007,199,254,740,993.0125");
  expect(["XYZ", "XXX", "USDT"].map((code) => formatIn(code, "1234.5"))).toEqual([
    "XYZ\u00a01,234.50",
    "XXX\u00a01,234.50",
    "USDT\u00a01,234.50",
  ]);
  expect(formatIn("USDT", "1234.5", { signed: true })).toBe("+USDT\u00a01,234.50");
  // A loss too small to show has no minus.
  expect(["-0.00", "-0.00001"].map((value) => formatIn("USD", value))).toEqual(["$0.00", "$0.00"]);
});

it("writes a price bare for rupees and with its sign for any other currency", () => {
  expect([formatPriceIn("INR", "1300"), formatPriceIn("USD", "41.2")]).toEqual([
    "1,300.00",
    "$41.20",
  ]);
  expect([currencySign("INR"), currencySign("USD"), currencyName("USD")]).toEqual([
    "₹",
    "$",
    "US Dollar (USD)",
  ]);
});

it("tells opening hours in the reader's time, with the exchange's behind", () => {
  const opens = "2026-11-27T09:30:00-05:00";
  expect(formatOpening(opens, "America/New_York")).toBe("27 Nov, 20:00 IST (27 Nov, 09:30 EST)");
  expect(formatOpening("2026-11-27T09:15:00+05:30", "Asia/Kolkata")).toBe("27 Nov, 09:15 IST");
});
