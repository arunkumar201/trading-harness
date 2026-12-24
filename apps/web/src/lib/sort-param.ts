import { createParser } from "nuqs";

export interface SortBy<Key extends string> {
  key: Key;
  descending: boolean;
}

/** "volume" has the largest first and "-volume" the smallest, and the same for every column. */
export const parseAsSortBy = <Key extends string>(keys: readonly Key[]) =>
  createParser<SortBy<Key>>({
    parse: (value) => {
      const descending = !value.startsWith("-");
      const key = keys.find((item) => item === (descending ? value : value.slice(1)));
      return key ? { key, descending } : null;
    },
    serialize: ({ key, descending }) => (descending ? key : `-${key}`),
    eq: (a, b) => a.key === b.key && a.descending === b.descending,
  });
