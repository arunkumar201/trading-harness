/** Which watchlist to show and to save, from the one in this browser and the one of the account. */

const MOST_SYMBOLS = 500;
/** As the backend takes them: TCS, or BSE:TCS. */
export const SYMBOL = /^([A-Z]{2,8}:)?[A-Z0-9&._-]{1,32}$/;

type List = readonly string[];

const isSame = (a: List, b: List): boolean =>
  a.length === b.length && a.every((x, i) => x === b[i]);

/** Both sides' changes since `base`. With changes on both, the account's order counts. */
function merge(base: List, mine: List, theirs: List): string[] {
  if (isSame(mine, base)) return [...theirs];
  if (isSame(theirs, base)) return [...mine];
  const removed = base.filter((symbol) => !mine.includes(symbol));
  const added = mine.filter((symbol) => !base.includes(symbol));
  const kept = theirs.filter((symbol) => !removed.includes(symbol));
  return [...new Set([...kept, ...added])].slice(0, MOST_SYMBOLS);
}

export interface Plan {
  show: string[];
  /** What to compare the next change with. */
  base: string[];
  push: boolean;
}

export function planWatchlist({
  mine,
  saved,
  person,
  theirs,
  symbols,
  starting,
  invented = [],
}: {
  mine: List;
  /** The account's list when this browser last saw it, and whose account that was. */
  saved: { owner: string; symbols: List } | null;
  person: string;
  /** The account's list now. Null when it never had one. */
  theirs: List | null;
  /** Every stock of this market, with a price or without. */
  symbols: List;
  starting: List;
  /** Made-up demo companies, which no list keeps while the prices are real. */
  invented?: List;
}): Plan {
  const known = new Set(symbols);
  const made = new Set(invented);
  /** A list of made-up companies alone becomes the starting one. */
  const real = (list: List): List => {
    const kept = list.filter((symbol) => !made.has(symbol));
    return kept.length || !list.length ? kept : starting;
  };
  const account = theirs && real(theirs);
  const dropped = theirs?.some((symbol) => made.has(symbol)) ?? false;
  // Another market, such as the sample one, where none of these stocks exists.
  const isForeign = (list: List) => list.length > 0 && !list.some((symbol) => known.has(symbol));
  const ofSomeoneElse = saved !== null && saved.owner !== person;

  const clean = [...new Set(real(mine))]
    .filter((symbol) => SYMBOL.test(symbol))
    .slice(0, MOST_SYMBOLS);
  const local = ofSomeoneElse || isForeign(clean) ? [...starting] : clean;
  const isUntouched = isSame(local, starting);
  const kept = saved && !ofSomeoneElse ? real(saved.symbols) : null;
  const last = kept && !isForeign(kept) ? [...kept] : null;
  // A list from before accounts kept one: everything in it was added, unless nobody ever chose it.
  const base = last ?? (isUntouched ? local : []);

  if (account === null) return { show: local, base, push: !isUntouched };
  // The saved list stays as it is for its own market, until this person changes the one they see.
  if (isForeign(account)) return { show: local, base, push: dropped || !isSame(local, base) };
  const show = merge(base, local, account);
  return { show, base: [...account], push: dropped || !isSame(show, account) };
}
