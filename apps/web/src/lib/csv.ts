/** Tables as CSV files that Excel, Google Sheets and LibreOffice open as they are. */

import { IST, useDisplay, zoneTitle } from "./display";

export type Cell = string | number | null | undefined;

export interface Column<Row> {
  /** A function where it depends on what the person chose. */
  title: string | (() => string);
  value: (row: Row) => Cell;
}

const PLAIN_NUMBER = /^-?\d+(\.\d+)?$/;
/** What a spreadsheet may take for the start of a formula, also after spaces and in full width. */
const FORMULA_START = /^[\s\p{Cc}]*[=+\-@＝＋－＠|%]|^[\t\r\n]/u;

/**
 * A text that a spreadsheet could run as a formula gets an apostrophe in front, which makes it text.
 * Reasons and names are typed by people, so one could hold `=HYPERLINK(...)`. Numbers stay numbers.
 */
function field(cell: Cell): string {
  if (cell === null || cell === undefined) return "";
  const text = String(cell);
  const safe = !PLAIN_NUMBER.test(text) && FORMULA_START.test(text) ? `'${text}` : text;
  return /[",;\r\n\t']|^\s|\s$/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

export function toCsv<Row>(columns: readonly Column<Row>[], rows: readonly Row[]): string {
  const lines = [
    columns.map(({ title }) => field(typeof title === "string" ? title : title())),
    ...rows.map((row) => columns.map(({ value }) => field(value(row)))),
  ];
  return lines.map((line) => `${line.join(",")}\r\n`).join("");
}

// The Swedish way to write a date is 2026-12-22 14:05:09, which spreadsheets sort and read as a time.
const momentIn = (zone: string) =>
  new Intl.DateTimeFormat("sv-SE", { timeZone: zone, dateStyle: "short", timeStyle: "medium" });
// Kept, because a file can have thousands of rows and making a formatter is slow.
const inIndia = momentIn(IST);

const moment = (at: Date, zone: string): string =>
  (zone === IST ? inIndia : momentIn(zone)).format(at);

/** The title of a column of `csvTime`: Placed (IST) */
export const csvTimeTitle = (what: string) => (): string => `${what} (${zoneTitle()})`;

/** 2026-12-22 14:05:09, in the person's zone. Use `csvTimeTitle` for the title, which says the zone. */
export const csvTime = (
  at: string | null | undefined,
  zone = useDisplay.getState().zone,
): string => (at ? moment(new Date(at), zone) : "");

/** orders-2026-12-22.csv, with today's date in the person's zone. */
export const csvName = (what: string, zone = useDisplay.getState().zone): string =>
  `${what}-${moment(new Date(), zone).slice(0, 10)}.csv`;
