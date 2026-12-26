/**
 * Every number and date the workspace shows goes through here. Where no currency, style or zone is
 * asked for, that means rupees and what the person chose, which is Indian grouping and IST at first.
 */

import type { Money } from "@/api/types";

import { IST, useDisplay, type NumberStyle } from "./display";

const MISSING = "–";

const LOCALE = { indian: "en-IN", western: "en-US" } as const satisfies Record<NumberStyle, string>;

const chosen = (): NumberStyle => useDisplay.getState().numbers;

/** Writes numbers in the style that the person chose, unless asked for one. */
export function numberFormat(options: Intl.NumberFormatOptions) {
  const formats: Record<NumberStyle, Intl.NumberFormat> = {
    indian: new Intl.NumberFormat(LOCALE.indian, options),
    western: new Intl.NumberFormat(LOCALE.western, options),
  };
  return { format: (value: Digits, style = chosen()): string => formats[style].format(value) };
}

const price = numberFormat({ minimumFractionDigits: 2, maximumFractionDigits: 2 });
const whole = numberFormat({ maximumFractionDigits: 0 });
const short = numberFormat({ maximumFractionDigits: 1 });
const units = numberFormat({ maximumFractionDigits: 8 });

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

type Decimals = "own" | "whole" | "rate";

// Making a formatter is slow, and a table asks for the same few again and again.
const moneyFormats = new Map<string, Intl.NumberFormat>();

function moneyFormat(code: string, decimals: Decimals): Intl.NumberFormat {
  const style = useDisplay.getState().money ?? (code === "INR" ? "indian" : "western");
  const key = `${code} ${decimals} ${style}`;
  let format = moneyFormats.get(key);
  if (!format) {
    format = new Intl.NumberFormat(LOCALE[style], {
      style: "currency",
      currency: code,
      // The code for "no currency" has the sign ¤, which tells a reader nothing.
      currencyDisplay: code === "XXX" ? "code" : "symbol",
      ...(decimals === "whole" && { minimumFractionDigits: 0, maximumFractionDigits: 0 }),
      ...(decimals === "rate" && { maximumFractionDigits: 4 }),
    });
    moneyFormats.set(key, format);
  }
  return format;
}

function writeMoney(value: Digits, currency: string, decimals: Decimals, signed: boolean): string {
  const code = currency.toUpperCase();
  // Intl refuses a code that is not three letters.
  const isCode = /^[A-Z]{3}$/.test(code);
  const digits = moneyFormat(isCode ? code : "XXX", decimals).format(withoutSign(value));
  const prefix = signed ? sign(value, digits) : isBelowZero(value) ? "-" : "";
  return prefix + (isCode ? digits : digits.replace("XXX", () => currency));
}

/**
 * Money with the sign, the decimals and the grouping of its currency: ₹1,00,000.00, $100,000.00 or
 * ¥100,000. Someone who chose a number style gets that grouping for every currency. A code without
 * a sign, or one that nobody knows, stands in front of the number.
 * `whole` leaves out the paise or cents, and `signed` gives a gain its plus.
 */
export function formatMoney(
  value: Amount,
  currency: string,
  { whole = false, signed = false }: { whole?: boolean; signed?: boolean } = {},
): string {
  return isAmount(value) ? writeMoney(value, currency, whole ? "whole" : "own", signed) : MISSING;
}

/** ₹ or $, for a label. */
export const currencySign = (currency: string): string =>
  moneyFormat(currency, "own")
    .formatToParts(0)
    .find(({ type }) => type === "currency")?.value ?? currency;

const CURRENCY = new Intl.DisplayNames("en-IN", { type: "currency" });
const COUNTRY = new Intl.DisplayNames("en-IN", { type: "region" });

/** Indian Rupee (INR) */
export const currencyName = (code: string): string => `${CURRENCY.of(code) ?? code} (${code})`;

/** The backend sends two letters: "IN" is India. Anything else stays as it came. */
export const countryName = (country: string): string =>
  /^[A-Z]{2}$/.test(country) ? (COUNTRY.of(country) ?? country) : country;

/** A price of a share beside its name: 1,300.00 for one in rupees, and $41.20 for any other. */
export function formatPriceIn(currency: string, value: Amount): string {
  return currency === "INR" ? formatPrice(value) : formatMoney(value, currency);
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

/** As formatMoney, but a rate keeps up to four decimals: ₹84.2575. Nothing has no minus. */
export function formatIn(
  currency: string,
  value: Amount,
  { signed = false }: { signed?: boolean } = {},
): string {
  if (!isAmount(value)) return MISSING;
  const text = writeMoney(value, currency, "rate", true);
  return signed ? text : text.replace(/^\+/, "");
}

/** Shares or lots at a broker, which may be a part of one: 12, 0.125 */
export function formatUnits(value: Amount): string {
  return isAmount(value) ? units.format(value) : MISSING;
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
  return unit ? `${short.format(value / unit[0], style)} ${unit[1]}` : whole.format(value, style);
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

const behindMine = (mine: string, exchange: string): string =>
  mine === exchange ? mine : `${mine} (${exchange})`;

/** 14:05:09 IST. For a reader elsewhere the exchange's time stands behind: 03:35:09 EST (14:05:09 IST) */
export function formatDeadline(value: When): string {
  return behindMine(
    formatTime(value, { zoneName: true }),
    formatTime(value, { zone: IST, zoneName: true }),
  );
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

/** When a market opens or closes. For a reader elsewhere: 28 Dec, 20:00 IST (28 Dec, 09:30 EST) */
export function formatOpening(value: When, exchangeZone: string): string {
  return behindMine(
    formatDateTime(value, { zoneName: true }),
    formatDateTime(value, { zone: exchangeZone, zoneName: true }),
  );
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
