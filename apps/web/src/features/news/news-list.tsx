import type { ReactNode } from "react";

import { formatDate } from "@/lib/format";

import { AnnouncementRow } from "./announcement-row";
import { byDay, type NewsEntry } from "./entries";
import { HeadlineRow, ImpactRow } from "./event-row";

const TAGS = { headline: "Headline", impact: "Impact", announcement: "Announcement" } as const;

const dayOf = (moment: number | null): string =>
  moment === null ? "Time not given" : formatDate(moment);

/** The rows under the day they happened on, newest first. */
export function NewsList({
  label,
  entries,
  showKind,
  sampleOf,
  children,
}: {
  label: string;
  entries: readonly NewsEntry[];
  showKind: boolean;
  /** Words for the mark on one made-up row, or null where the whole list has it. */
  sampleOf: (entry: NewsEntry) => string | null;
  children: ReactNode;
}) {
  return (
    <div
      role="region"
      aria-label={label}
      // Often nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      className="@container min-h-0 flex-1 overflow-y-auto overscroll-contain focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
    >
      {byDay(entries, dayOf).map(({ day, entries: rows }) => (
        <section key={day} aria-label={day}>
          <h3 className="sticky top-0 z-10 border-b bg-muted px-3 py-0.5 text-2xs font-medium text-muted-foreground">
            {day}
          </h3>
          <ul>
            {rows.map((entry, i) => (
              // Two announcements can be the same in every field, and rows hold no state.
              // oxlint-disable-next-line react/no-array-index-key
              <Entry key={i} entry={entry} showKind={showKind} sample={sampleOf(entry)} />
            ))}
          </ul>
        </section>
      ))}
      {children}
    </div>
  );
}

function Entry({
  entry,
  showKind,
  sample,
}: {
  entry: NewsEntry;
  showKind: boolean;
  sample: string | null;
}) {
  const shared = { tag: showKind ? TAGS[entry.kind] : null, sample };
  if (entry.kind === "headline") return <HeadlineRow event={entry.event} {...shared} />;
  if (entry.kind === "impact") return <ImpactRow event={entry.event} {...shared} />;
  return <AnnouncementRow ticker={entry.ticker} item={entry.item} {...shared} />;
}
