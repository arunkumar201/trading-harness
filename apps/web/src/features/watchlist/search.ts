import type { Instrument } from "@/api/types";
import { useDisplay } from "@/lib/display";
import { compareKeys, exchangeOf, EXCHANGES, tickerOf } from "@/lib/instrument";

/** Lower is better, null is no match. A typed symbol should beat a company that merely contains it. */
function rank(instrument: Instrument, query: string): number | null {
  const symbol = tickerOf(instrument.symbol).toLowerCase();
  const name = instrument.name.toLowerCase();
  if (symbol === query) return 0;
  if (symbol.startsWith(query)) return 1;
  if (name.startsWith(query)) return 2;
  if (name.includes(` ${query}`)) return 3;
  if (symbol.includes(query)) return 4;
  return name.includes(query) ? 5 : null;
}

/** From A to Z, with a company's listing on the market that opens first before its other one. */
function compareListings(a: string, b: string): number {
  if (tickerOf(a) !== tickerOf(b)) return compareKeys(a, b);
  const { market } = useDisplay.getState();
  return Number(exchangeOf(b) === market) - Number(exchangeOf(a) === market);
}

export function searchInstruments(
  instruments: readonly Instrument[],
  text: string,
  limit = 8,
): Instrument[] {
  const typed = text.trim().toLowerCase();
  if (!typed) return [];
  // "bse tcs" and "BSE:TCS" ask for one exchange. "bse" alone may be the start of a name.
  const [first, ...rest] = typed.split(/[:\s]+/);
  const exchange = rest.length ? EXCHANGES.find((name) => name.toLowerCase() === first) : undefined;
  const query = exchange ? rest.join(" ") : typed;
  return instruments
    .filter(({ symbol }) => !exchange || exchangeOf(symbol) === exchange)
    .flatMap((instrument) => {
      const score = rank(instrument, query);
      return score === null ? [] : [{ instrument, score }];
    })
    .sort((a, b) => a.score - b.score || compareListings(a.instrument.symbol, b.instrument.symbol))
    .slice(0, limit)
    .map(({ instrument }) => instrument);
}
