import { describe, expect, it, vi } from "vitest";

import { csvName, csvTime, toCsv } from "./csv";

const one = (value: string | number | null) =>
  toCsv([{ title: "A", value: (row: typeof value) => row }], [value]).split("\r\n")[1];

describe("toCsv", () => {
  it("writes a header and one line for each row", () => {
    const columns = [
      { title: "Symbol", value: (row: { symbol: string }) => row.symbol },
      { title: "Quantity", value: () => 12 },
    ];
    expect(toCsv(columns, [{ symbol: "TCS" }])).toBe("Symbol,Quantity\r\nTCS,12\r\n");
  });

  it.each(["=1+1", "+1+1", "-1+1", "@SUM(A1)", "  =1", "\t=1", "＝1", '=HYPERLINK("http://x")'])(
    "makes %j text and not a formula",
    (text) => expect(one(text)).toMatch(/^"'/),
  );

  it("leaves numbers alone, also below zero", () => {
    expect(one("-1240.50")).toBe("-1240.50");
    expect(one(-3)).toBe("-3");
    expect(one(null)).toBe("");
  });

  it("quotes commas, quotes and line breaks", () => {
    expect(toCsv([{ title: "A", value: (row: string) => row }], ['a "b", c\nd'])).toBe(
      'A\r\n"a ""b"", c\nd"\r\n',
    );
  });
});

it("writes times in IST", () => {
  expect(csvTime("2026-12-22T20:00:00Z")).toBe("2026-12-23 01:30:00");
  expect(csvTime(null)).toBe("");
});

it("writes times and names files in another zone", () => {
  expect(csvTime("2026-12-22T20:00:00Z", "America/New_York")).toBe("2026-12-22 15:00:00");
  vi.useFakeTimers({ now: new Date("2026-12-22T20:00:00Z") });
  try {
    expect(csvName("orders")).toBe("orders-2026-12-23.csv");
    expect(csvName("orders", "America/New_York")).toBe("orders-2026-12-22.csv");
  } finally {
    vi.useRealTimers();
  }
});

it("writes a summer time by the hour of that season", () => {
  expect(csvTime("2026-07-22T10:00:00Z", "America/New_York")).toBe("2026-07-22 06:00:00");
});
