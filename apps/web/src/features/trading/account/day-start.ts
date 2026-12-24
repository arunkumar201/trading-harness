import { usePerformance } from "@/api/queries";
import type { AccountSnapshot, Money, PaperPerformance } from "@/api/types";

/** What the account was worth at the close before this session, or why nobody knows. */
export type DayStart =
  | { equity: Money; reason: null }
  /** `short` is the reason in a word or two, for a row with no room for more. */
  | { equity: null; reason: string; short: string };

const missing = (reason: string, short: string): DayStart => ({ equity: null, reason, short });

export const FIRST_DAY = "Starts after the first full session.";

/**
 * The last point of the curve is this session's own and still moves, so it is the one before that
 * counts. A curve that ends on another day than the account is from before the session changed.
 */
export function dayStart(
  account: Pick<AccountSnapshot, "as_of">,
  performance: Pick<PaperPerformance, "as_of" | "points">,
): DayStart {
  if (performance.as_of !== account.as_of)
    return missing("Waiting for the figures of this session.", "updating");
  const before = performance.points.findLast(({ date }) => date < account.as_of);
  return before ? { equity: before.equity, reason: null } : missing(FIRST_DAY, "first day");
}

export function useDayStart(account: AccountSnapshot): DayStart {
  const { data, isError } = usePerformance(account.as_of);
  if (data) return dayStart(account, data);
  return isError
    ? missing("The last close did not load.", "not loaded")
    : missing("Loading the last close.", "loading");
}
