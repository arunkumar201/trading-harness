import { expect, it } from "vitest";

import { chargesInPaise, deliveryCharges } from "./charges";

const trade = { side: "SELL", value: 100_000, date: "2026-12-31" } as const;

it("takes each exchange's own fee, and BSE's lower one from 2027", () => {
  const fee = (exchange: "NSE" | "BSE", date: string) =>
    deliveryCharges({ ...trade, exchange, date }).exchange;
  expect(fee("NSE", "2026-12-31")).toBeCloseTo(3.07, 8);
  expect(fee("NSE", "2027-01-01")).toBeCloseTo(3.07, 8);
  expect(fee("BSE", "2026-12-31")).toBeCloseTo(3.75, 8);
  expect(fee("BSE", "2027-01-01")).toBeCloseTo(3, 8);
});

it("rounds each charge to whole paise", () => {
  // On ₹1,00,000 sold on BSE: STT 100.00, exchange 3.75, SEBI 0.10, GST 0.69.
  expect(chargesInPaise({ ...trade, value: 10_000_000, exchange: "BSE" })).toBe(10_454);
});
