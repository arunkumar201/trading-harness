import { useListings } from "@/api/queries";
import type { Instrument } from "@/api/types";

import { SYMBOL } from "./watchlist-plan";

/** The most one lookup takes. */
const MOST_ASKED = 100;

/**
 * What the list of every share says about those of `asked` that have no price. Put the symbols that
 * matter first: only 100 are asked about.
 */
export function useUnpriced(
  instruments: readonly Instrument[] | undefined,
  asked: readonly (string | null)[],
) {
  const priced = new Set(instruments?.map(({ symbol }) => symbol));
  // Before the price list is there, nobody knows which have no price.
  const unpriced = instruments
    ? [...new Set(asked)].filter(
        (symbol): symbol is string => !!symbol && SYMBOL.test(symbol) && !priced.has(symbol),
      )
    : [];
  const { data, isPending, isError } = useListings(unpriced.slice(0, MOST_ASKED).sort());
  return {
    found: unpriced.length ? data : undefined,
    waiting: unpriced.length > 0 && isPending,
    /** The lookup told nothing, so nobody may be moved off a stock because of it. */
    failed: unpriced.length > 0 && isError,
  };
}
