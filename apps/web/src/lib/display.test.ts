import { afterEach, expect, it } from "vitest";

import { formatCrosshairTime, toChartTime } from "@/features/chart/time";
import { ORDER_COLUMNS } from "@/features/trading/orders/order-csv";
import { searchInstruments } from "@/features/watchlist/search";

import { toCsv } from "./csv";
import { INDIA, isKnownZone, useDisplay } from "./display";
import {
  formatCompact,
  formatDate,
  formatDateTime,
  formatDeadline,
  formatInr,
  formatMoney,
  formatPrice,
  formatQuantity,
  formatSession,
} from "./format";

const CLOSE = "2026-12-22T10:00:00Z"; // 15:30 in India

afterEach(() => useDisplay.setState(INDIA));

it("shows times in the chosen zone, and the days of sessions in the exchange's", () => {
  expect(formatDateTime(CLOSE)).toBe("22 Dec, 15:30");
  useDisplay.setState({ zone: "Pacific/Auckland" });
  expect(formatDateTime(CLOSE)).toBe("22 Dec, 23:00");
  const late = "2026-12-22T12:00:00Z";
  expect(formatDate(late)).toBe("23 Dec 2026");
  expect(formatSession(late)).toBe("22 Dec 2026");
});

it("names the exchange's time beside a deadline", () => {
  expect(formatDeadline(CLOSE)).toBe("15:30:00 IST");
  useDisplay.setState({ zone: "America/New_York" });
  expect(formatDeadline(CLOSE)).toBe("05:00:00 EST (15:30:00 IST)");
  const time = toChartTime(Date.parse(CLOSE) / 1000, "15m");
  expect(formatCrosshairTime(time, "15m")).toMatch(/15:30 IST$/);
});

const shown = () => [
  formatPrice(100000),
  formatQuantity(100000),
  formatCompact(1_240_000),
  formatInr("100000"),
  formatMoney(100000, "USD"),
];

it("groups every number in the chosen style", () => {
  expect(shown()).toEqual(["1,00,000.00", "1,00,000", "12.4 L", "₹1,00,000.00", "$100,000.00"]);
  useDisplay.setState({ numbers: "western", money: "western" });
  expect(shown()).toEqual(["100,000.00", "100,000", "1.2 M", "₹100,000.00", "$100,000.00"]);
  useDisplay.setState({ numbers: "indian", money: "indian" });
  expect(shown()[4]).toBe("$1,00,000.00");
});

const title = () => toCsv(ORDER_COLUMNS, []).split(",")[0];

it("names the zone in the titles of a file", () => {
  expect(title()).toBe("Placed (IST)");
  useDisplay.setState({ zone: "America/New_York" });
  expect(title()).toBe("Placed (America/New_York)");
});

const stock = (symbol: string, exchange: string) => ({
  symbol,
  name: "Tata Consultancy",
  sector: "IT",
  exchange,
  isin: null,
});

it("finds the listing on the first market first", () => {
  const both = [stock("TCS", "NSE"), stock("BSE:TCS", "BSE")];
  const found = () => searchInstruments(both, "tcs").map(({ symbol }) => symbol);
  expect(found()).toEqual(["TCS", "BSE:TCS"]);
  useDisplay.setState({ market: "BSE" });
  expect(found()).toEqual(["BSE:TCS", "TCS"]);
});

it("knows which zones this browser has", () => {
  expect(isKnownZone("Europe/London")).toBe(true);
  expect(isKnownZone("Mars/Olympus")).toBe(false);
});
