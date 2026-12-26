/** How this person reads times and numbers. `workspace/use-display-sync.ts` fills it in. */

import { create } from "zustand";

import type { IndianExchange } from "./instrument";

/** The zone of the exchanges. Deadlines and opening hours always name it. */
export const IST = "Asia/Kolkata";

/** 1,00,000 and 12.4 L, or 100,000 and 1.2 M. */
export type NumberStyle = "indian" | "western";

export interface Display {
  zone: string;
  numbers: NumberStyle;
  /** For amounts of money. Null groups each amount as its own currency does. */
  money: NumberStyle | null;
  /** The market that opens first. */
  market: IndianExchange;
}

export const INDIA: Display = { zone: IST, numbers: "indian", money: null, market: "NSE" };

/**
 * The functions of `format.ts` read it by themselves, but only while something is drawn. A component
 * in `memo` or `useMemo` that shows a time or a number has to call this too, or it keeps the old one.
 */
export const useDisplay = create<Display>()(() => INDIA);

/** Whether this browser can show times there. Another one may know more zones. */
export function isKnownZone(zone: string): boolean {
  try {
    return Boolean(new Intl.DateTimeFormat("en", { timeZone: zone }));
  } catch {
    return false;
  }
}

/** For the title of a column: IST, or America/New_York, whose short name changes with the season. */
export const zoneTitle = (zone = useDisplay.getState().zone): string =>
  zone === IST ? "IST" : zone;
