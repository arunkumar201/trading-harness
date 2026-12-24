/** Tables as CSV files that Excel, Google Sheets and LibreOffice open as they are. */

export type Cell = string | number | null | undefined;

export interface Column<Row> {
  title: string;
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
    columns.map(({ title }) => field(title)),
    ...rows.map((row) => columns.map(({ value }) => field(value(row)))),
  ];
  return lines.map((line) => `${line.join(",")}\r\n`).join("");
}

// The Swedish way to write a date is 2026-12-22 14:05:09, which spreadsheets sort and read as a time.
const moment = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Kolkata",
  dateStyle: "short",
  timeStyle: "medium",
});

/** 2026-12-22 14:05:09 in IST. The title of the column has to say IST. */
export const csvTime = (at: string | null | undefined): string =>
  at ? moment.format(new Date(at)) : "";

/** orders-2026-12-22.csv, with today's date in IST. */
export const csvName = (what: string): string =>
  `${what}-${moment.format(new Date()).slice(0, 10)}.csv`;
