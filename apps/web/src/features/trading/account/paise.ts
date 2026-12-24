/**
 * Sums of money in whole paise, so that adding many of them loses nothing. The page only shows these:
 * what the account books is worked out by the backend, in decimals.
 */
import type { Money } from "@/api/types";

const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/;

/** From the API's decimal text, digit by digit, or from a live price. Halves round away from zero. */
export function toPaise(amount: Money | number): number {
  if (typeof amount === "number") return Math.sign(amount) * Math.round(Math.abs(amount) * 100);
  const [, sign, whole, part = ""] = DECIMAL.exec(amount) ?? [];
  if (whole === undefined) return Number.NaN;
  const digits = part.padEnd(3, "0");
  const paise = Number(whole + digits.slice(0, 2)) + (Number(digits[2]) >= 5 ? 1 : 0);
  return sign && paise ? -paise : paise;
}

/** Only to show it, through lib/format.ts. */
export const toRupees = (paise: number): number => paise / 100;

/** `part` in percent of `whole`, or null when there is no whole. */
export const percentOf = (part: number, whole: number): number | null =>
  whole > 0 ? (part / whole) * 100 : null;
