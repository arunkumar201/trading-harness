/** Every number and date the workspace shows goes through here. Indian grouping, IST times. */

import type { Money } from "@/api/types";

const IST = "Asia/Kolkata";
const MISSING = "–";

const price = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const whole = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const units = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 8 });
const oneDecimal = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 });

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

/** Rupees with paise: ₹1,00,000.00 */
export function formatInr(value: Amount): string {
  if (!isAmount(value)) return MISSING;
  return `${isBelowZero(value) ? "-" : ""}₹${price.format(withoutSign(value))}`;
}

/** Rupees with no paise, for totals: ₹10,00,000 */
export function formatInrWhole(value: Amount): string {
  if (!isAmount(value)) return MISSING;
  return `${isBelowZero(value) ? "-" : ""}₹${whole.format(withoutSign(value))}`;
}

/** Profit and loss, always with its sign: +₹1,240.50 */
export function formatSignedInr(value: Amount): string {
  if (!isAmount(value)) return MISSING;
  const digits = price.format(withoutSign(value));
  return `${sign(value, digits)}₹${digits}`;
}

/**
 * An amount in the currency it is in: $1,200.00 or ₹1,00,000.00. Rates keep up to four digits.
 * `currency` is a three-letter code.
 */
export function formatIn(
  currency: string,
  value: Amount,
  { signed = false }: { signed?: boolean } = {},
): string {
  if (!isAmount(value)) return MISSING;
  return new Intl.NumberFormat(currency === "INR" ? "en-IN" : "en-US", {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
    signDisplay: signed ? "exceptZero" : "negative",
  }).format(value);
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

/** Short volumes and values in lakh and crore: 12.4 L, 3.1 Cr */
export function formatCompact(value: Maybe): string {
  if (!isNumber(value)) return MISSING;
  const size = Math.abs(value);
  if (size >= 1e7) return `${oneDecimal.format(value / 1e7)} Cr`;
  if (size >= 1e5) return `${oneDecimal.format(value / 1e5)} L`;
  if (size >= 1e3) return `${oneDecimal.format(value / 1e3)} K`;
  return whole.format(value);
}

type When = string | number | Date | null | undefined;

function format(value: When, options: Intl.DateTimeFormatOptions): string {
  if (value === null || value === undefined || value === "") return MISSING;
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return MISSING;
  return new Intl.DateTimeFormat("en-IN", { timeZone: IST, ...options }).format(date);
}

/** 22 Dec 2026. A plain YYYY-MM-DD stays on its own day. */
export function formatDate(value: When): string {
  return format(value, { day: "numeric", month: "short", year: "numeric" });
}

/** 14:05:09, IST */
export function formatTime(value: When): string {
  return format(value, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

/** 22 Dec, 14:05, IST */
export function formatDateTime(value: When): string {
  return format(value, {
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
