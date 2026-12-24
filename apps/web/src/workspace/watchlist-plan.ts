/** Which watchlist to show and to save, from the one in this browser and the one of the account. */

const MOST_SYMBOLS = 500;
/** As the backend takes them: TCS, or BSE:TCS. */
const SYMBOL = /^([A-Z]{2,8}:)?[A-Z0-9&._-]{1,32}$/;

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
}: {
  mine: List;
  /** The account's list when this browser last saw it, and whose account that was. */
  saved: { owner: string; symbols: List } | null;
  person: string;
  /** The account's list now. Null when it never had one. */
  theirs: List | null;
  /** Every stock of this market. */
  symbols: List;
  starting: List;
}): Plan {
  const known = new Set(symbols);
  // Another market, such as the sample one, where none of these stocks exists.
  const isForeign = (list: List) => list.length > 0 && !list.some((symbol) => known.has(symbol));
  const ofSomeoneElse = saved !== null && saved.owner !== person;

  const clean = [...new Set(mine)].filter((symbol) => SYMBOL.test(symbol)).slice(0, MOST_SYMBOLS);
  const local = ofSomeoneElse || isForeign(clean) ? [...starting] : clean;
  const isUntouched = isSame(local, starting);
  const last = saved && !ofSomeoneElse && !isForeign(saved.symbols) ? [...saved.symbols] : null;
  // A list from before accounts kept one: everything in it was added, unless nobody ever chose it.
  const base = last ?? (isUntouched ? local : []);

  if (theirs === null) return { show: local, base, push: !isUntouched };
  // The saved list stays as it is for its own market, until this person changes the one they see.
  if (isForeign(theirs)) return { show: local, base, push: !isSame(local, base) };
  const show = merge(base, local, theirs);
  return { show, base: [...theirs], push: !isSame(show, theirs) };
}
