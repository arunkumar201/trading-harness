/**
 * Every number and date the workspace shows goes through here. Where no currency, style or zone is
 * asked for, that means rupees and what the person chose, which is Indian grouping and IST at first.
 */

import type { Money } from "@/api/types";

import { IST, useDisplay, type NumberStyle } from "./display";

const MISSING = "–";

const LOCALE = { indian: "en-IN", western: "en-US" } as const satisfies Record<NumberStyle, string>;

const inBoth = (options: Intl.NumberFormatOptions): Record<NumberStyle, Intl.NumberFormat> => ({
  indian: new Intl.NumberFormat(LOCALE.indian, options),
  western: new Intl.NumberFormat(LOCALE.western, options),
});
const prices = inBoth({ minimumFractionDigits: 2, maximumFractionDigits: 2 });
const wholes = inBoth({ maximumFractionDigits: 0 });
const shorts = inBoth({ maximumFractionDigits: 1 });

const chosen = (): NumberStyle => useDisplay.getState().numbers;
const price = { format: (value: Digits) => prices[chosen()].format(value) };
const whole = { format: (value: Digits) => wholes[chosen()].format(value) };

type Maybe = number | null | undefined;
/** A number, or an amount as the API sends it. Text is formatted as it stands, never as a number. */
type Amount = Money | Maybe;
type Digits = number | `${number}`;

const isNumber = (value: Maybe): value is number =>
  typeof value === "number" && Number.isFinite(value);

const isAmount = (value: Amount): value is Digits =>
  typeof value === "string" ? /^-?\d+(\.\d+)?$/.test(value) : isNumber(value);

const isBelowZero = (value: Digits): boolean =>
  typeof value === "string" ? value.startsWith("-") : value < 0;

const withoutSign = (value: Digits): Digits =>
  typeof value === "string" ? (value.replace("-", "") as Digits) : Math.abs(value);

const sign = (value: Digits, rounded: string): string => {
  if (!/[1-9]/.test(rounded)) return "";
  return isBelowZero(value) ? "-" : "+";
};

export function formatPrice(value: Amount): string {
  return isAmount(value) ? price.format(value) : MISSING;
}

// Making a formatter is slow, and a table asks for the same few again and again.
const moneyFormats = new Map<string, Intl.NumberFormat>();

function moneyFormat(code: string, isWhole: boolean): Intl.NumberFormat {
  const style = useDisplay.getState().money ?? (code === "INR" ? "indian" : "western");
  const key = `${code} ${isWhole} ${style}`;
  let format = moneyFormats.get(key);
  if (!format) {
    format = new Intl.NumberFormat(LOCALE[style], {
      style: "currency",
      currency: code,
      // The code for "no currency" has the sign ¤, which tells a reader nothing.
      currencyDisplay: code === "XXX" ? "code" : "symbol",
      ...(isWhole && { minimumFractionDigits: 0, maximumFractionDigits: 0 }),
    });
    moneyFormats.set(key, format);
  }
  return format;
}

/**
 * Money with the sign, the decimals and the grouping of its currency: ₹1,00,000.00, $100,000.00 or
 * ¥100,000. Someone who chose a number style gets that grouping for every currency. A code without a sign, or one that nobody knows, stands in front of the number.
 * `whole` leaves out the paise or cents, and `signed` gives a gain its plus.
 */
export function formatMoney(
  value: Amount,
  currency: string,
  options: { whole?: boolean; signed?: boolean } = {},
): string {
  if (!isAmount(value)) return MISSING;
  const code = currency.toUpperCase();
  const isCode = /^[A-Z]{3}$/.test(code);
  const digits = moneyFormat(isCode ? code : "XXX", options.whole ?? false).format(
    withoutSign(value),
  );
  const prefix = options.signed ? sign(value, digits) : isBelowZero(value) ? "-" : "";
  // Intl refuses a code that is not three letters.
  return prefix + (isCode ? digits : digits.replace("XXX", () => currency));
}

/** Rupees with paise: ₹1,00,000.00 */
export function formatInr(value: Amount): string {
  return formatMoney(value, "INR");
}

/** Rupees with no paise, for totals: ₹10,00,000 */
export function formatInrWhole(value: Amount): string {
  return formatMoney(value, "INR", { whole: true });
}

/** Profit and loss, always with its sign: +₹1,240.50 */
export function formatSignedInr(value: Amount): string {
  return formatMoney(value, "INR", { signed: true });
}

export function formatSignedPrice(value: Maybe): string {
  if (!isNumber(value)) return MISSING;
  const digits = price.format(Math.abs(value));
  return `${sign(value, digits)}${digits}`;
}

/** `value` is already in percent: 1.24 gives +1.24% */
export function formatPercent(value: Maybe, options: { signed?: boolean } = {}): string {
  if (!isNumber(value)) return MISSING;
  const digits = price.format(Math.abs(value));
  const prefix = options.signed === false ? (value < 0 ? "-" : "") : sign(value, digits);
  return `${prefix}${digits}%`;
}

export function formatQuantity(value: Maybe): string {
  return isNumber(value) ? whole.format(value) : MISSING;
}

const UNITS: Record<NumberStyle, readonly (readonly [number, string])[]> = {
  indian: [
    [1e7, "Cr"],
    [1e5, "L"],
    [1e3, "K"],
  ],
  western: [
    [1e9, "B"],
    [1e6, "M"],
    [1e3, "K"],
  ],
};

/** Short volumes and values: 12.4 L and 3.1 Cr, or 1.2 M and 31 M in the western style. */
export function formatCompact(value: Maybe, style: NumberStyle = chosen()): string {
  if (!isNumber(value)) return MISSING;
  const unit = UNITS[style].find(([size]) => Math.abs(value) >= size);
  return unit ? `${shorts[style].format(value / unit[0])} ${unit[1]}` : wholes[style].format(value);
}

type When = string | number | Date | null | undefined;
/** `zone` is a name such as America/New_York. `zoneName` puts its short name behind: 05:00:00 EST */
interface ZoneOptions {
  zone?: string | undefined;
  zoneName?: boolean;
}

/** IST, EST or CET. Each locale knows the names of its own region only, and gives GMT+9 for others. */
function shortZoneName(date: Date, zone: string): string {
  const names = ["en-IN", "en-US", "en-GB"].map(
    (locale) =>
      new Intl.DateTimeFormat(locale, { timeZone: zone, timeZoneName: "short" })
        .formatToParts(date)
        .find(({ type }) => type === "timeZoneName")?.value ?? zone,
  );
  return names.find((name) => !/^GMT[+-]/.test(name)) ?? names[0] ?? zone;
}

function format(
  value: When,
  { zone = useDisplay.getState().zone, zoneName = false }: ZoneOptions,
  options: Intl.DateTimeFormatOptions,
): string {
  if (value === null || value === undefined || value === "") return MISSING;
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return MISSING;
  const text = new Intl.DateTimeFormat("en-IN", { timeZone: zone, ...options }).format(date);
  return zoneName ? `${text} ${shortZoneName(date, zone)}` : text;
}

/** 22 Dec 2026. A plain YYYY-MM-DD stays on its own day, in every zone. */
export function formatDate(value: When, zone: Pick<ZoneOptions, "zone"> = {}): string {
  const isPlainDay = typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
  return format(value, isPlainDay ? { zone: "UTC" } : zone, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

/**
 * The day of a trading session: the exchange's own, wherever the reader is. Use it for every "close
 * of" and "prices up to", whose moment can fall on another day elsewhere.
 */
export const formatSession = (value: When): string => formatDate(value, { zone: IST });

/** 14:05:09, in the person's zone unless asked otherwise */
export function formatTime(value: When, zone: ZoneOptions = {}): string {
  return format(value, zone, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

/** 14:05:09 IST. For a reader elsewhere the exchange's time stands behind: 03:35:09 EST (14:05:09 IST) */
export function formatDeadline(value: When): string {
  const exchange = formatTime(value, { zone: IST, zoneName: true });
  const mine = formatTime(value, { zoneName: true });
  return mine === exchange ? mine : `${mine} (${exchange})`;
}

/** 22 Dec, 14:05, in the person's zone unless asked otherwise */
export function formatDateTime(value: When, zone: ZoneOptions = {}): string {
  return format(value, zone, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** How long ago, rounded down: 12 s, 3 min, 2 h, 4 days */
export function formatAge(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  if (seconds < 60) return `${seconds} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`;
  if (seconds < 86_400) return `${Math.floor(seconds / 3600)} h`;
  const days = Math.floor(seconds / 86_400);
  return days === 1 ? "1 day" : `${days} days`;
}

/** The class for a gain, a loss or neither. Colour is never the only sign: the number has + or -. */
export function toneClass(value: Maybe): string {
  if (!isNumber(value) || value === 0) return "text-muted-foreground";
  return value > 0 ? "text-up" : "text-down";
}

/** "since 2026-11-18" as "since 18 Nov 2026" */
export const withPlainDates = (text: string): string =>
  text.replace(/\b\d{4}-\d{2}-\d{2}\b/g, (day) => formatDate(day));

/** The colour of a figure as it reads: a change so small that it shows as 0.00 is neither. */
export function toneOfText(text: string): string {
  return toneClass(text.startsWith("+") ? 1 : text.startsWith("-") ? -1 : 0);
}
