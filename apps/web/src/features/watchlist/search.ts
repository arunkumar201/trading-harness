import type { Instrument } from "@/api/types";

/** Lower is better, null is no match. A typed symbol should beat a company that merely contains it. */
function rank(instrument: Instrument, query: string): number | null {
  const symbol = instrument.symbol.toLowerCase();
  const name = instrument.name.toLowerCase();
  if (symbol === query) return 0;
  if (symbol.startsWith(query)) return 1;
  if (name.startsWith(query)) return 2;
  if (name.includes(` ${query}`)) return 3;
  if (symbol.includes(query)) return 4;
  return name.includes(query) ? 5 : null;
}

export function searchInstruments(
  instruments: readonly Instrument[],
  text: string,
  limit = 8,
): Instrument[] {
  const query = text.trim().toLowerCase();
  if (!query) return [];
  return instruments
    .flatMap((instrument) => {
      const score = rank(instrument, query);
      return score === null ? [] : [{ instrument, score }];
    })
    .sort((a, b) => a.score - b.score || a.instrument.symbol.localeCompare(b.instrument.symbol))
    .slice(0, limit)
    .map(({ instrument }) => instrument);
}
