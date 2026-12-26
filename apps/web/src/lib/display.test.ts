import { afterEach, expect, it } from "vitest";

import { formatCrosshairTime, toChartTime } from "@/features/chart/time";
import { ORDER_COLUMNS } from "@/features/trading/orders/order-csv";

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
  formatUnits,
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
  formatUnits(100000.125),
];

it("groups every number in the chosen style", () => {
  expect(shown()).toEqual([
    "1,00,000.00",
    "1,00,000",
    "12.4 L",
    "₹1,00,000.00",
    "$100,000.00",
    "1,00,000.125",
  ]);
  useDisplay.setState({ numbers: "western", money: "western" });
  expect(shown()).toEqual([
    "100,000.00",
    "100,000",
    "1.2 M",
    "₹100,000.00",
    "$100,000.00",
    "100,000.125",
  ]);
  useDisplay.setState({ numbers: "indian", money: "indian" });
  expect(shown()[4]).toBe("$1,00,000.00");
});

const title = () => toCsv(ORDER_COLUMNS, []).split(",")[0];

it("names the zone in the titles of a file", () => {
  expect(title()).toBe("Placed (IST)");
  useDisplay.setState({ zone: "America/New_York" });
  expect(title()).toBe("Placed (America/New_York)");
});

it("knows which zones this browser has", () => {
  expect(isKnownZone("Europe/London")).toBe(true);
  expect(isKnownZone("Mars/Olympus")).toBe(false);
});

// Left out: made-up data, the public site, and what an exchange or a schedule keeps in India's time.
const SOURCES = import.meta.glob<string>(
  ["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}", "!../api/**", "!../features/site/**", "!./**"],
  { query: "?raw", import: "default", eager: true },
);

it("has no screen that writes India's zone beside a time of the reader's", () => {
  const files = Object.entries(SOURCES);
  expect(files.length).toBeGreaterThan(200);
  // {formatTime(at)} IST, a column "Placed, IST", a label "Placed (IST)", and a zone of its own.
  const written = /format(Date)?Time\([^)]*\)\}? IST|\w, IST\s*<| \(IST\)|"Asia\/Kolkata"/;
  expect(files.filter(([, text]) => written.test(text)).map(([path]) => path)).toEqual([]);
});
