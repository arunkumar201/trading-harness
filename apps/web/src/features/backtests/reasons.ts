export interface Reason {
  text: string;
  count: number;
}

const NUMBER = /\d+(?:,\d+)*(?:\.\d+)?/g;

/**
 * Most often first. The backend writes the amounts of each order into its reason, so reasons that
 * differ only in numbers are one here, with "…" where the numbers differ.
 */
export function groupReasons(counts: Readonly<Record<string, number>>): Reason[] {
  const groups = new Map<string, { words: string[]; numbers: string[][]; count: number }>();
  for (const [text, count] of Object.entries(counts)) {
    const words = text.split(NUMBER);
    const key = JSON.stringify(words);
    const group = groups.get(key) ?? { words, numbers: [], count: 0 };
    group.numbers.push(text.match(NUMBER) ?? []);
    group.count += count;
    groups.set(key, group);
  }
  return [...groups.values()]
    .map(({ words, numbers, count }) => {
      const shown = numbers[0]?.map((value, at) =>
        numbers.every((found) => found[at] === value) ? value : "…",
      );
      return { text: words.map((word, at) => word + (shown?.[at] ?? "")).join(""), count };
    })
    .toSorted((a, b) => b.count - a.count);
}
