import type { ConversationSummary } from "@/api/types";
import { csvTime } from "@/lib/csv";

const DAY_MS = 86_400_000;

/** Counts days as they are in the person's zone, whatever the clock of this device says. */
const dayOf = (ms: number): number =>
  Date.parse(csvTime(new Date(ms).toISOString()).slice(0, 10)) / DAY_MS;

const nameOf = (age: number): string => {
  if (age <= 0) return "Today";
  if (age === 1) return "Yesterday";
  return age <= 7 ? "Last 7 days" : "Older";
};

export interface Group {
  title: string;
  items: ConversationSummary[];
}

/** Keeps the order of the list, which is newest first. */
export function byAge(items: readonly ConversationSummary[], now: number): Group[] {
  const groups: Group[] = [];
  for (const item of items) {
    const title = nameOf(dayOf(now) - dayOf(Date.parse(item.updated_at)));
    const last = groups.at(-1);
    if (last?.title === title) last.items.push(item);
    else groups.push({ title, items: [item] });
  }
  return groups;
}
