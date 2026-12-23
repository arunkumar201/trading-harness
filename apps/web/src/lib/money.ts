/**
 * Money and prices come from the API as decimal text, because a JavaScript number can't hold every
 * amount. Show the text itself, through format.ts. Turn it into a number only here, and only to
 * compare, to draw, or to work out something with a live price.
 */
import type { Money } from "@/api/types";

export function toNumber(amount: Money): number;
export function toNumber(amount: Money | null): number | null;
export function toNumber(amount: Money | null): number | null {
  return amount === null ? null : Number(amount);
}
