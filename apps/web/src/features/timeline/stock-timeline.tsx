import { useTimeline } from "@/api/queries";
import type { TimelineItem } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { formatDate, formatDateTime } from "@/lib/format";
import { safeUrl } from "@/lib/safe-url";

const KIND: Record<TimelineItem["kind"], string> = {
  announcement: "Announcement",
  news: "News",
  price_move: "Price",
};

/** What happened to one stock, newest first, read again while it is on the screen. */
export function StockTimeline({ symbol }: { symbol: string }) {
  const { data, error, refetch } = useTimeline(symbol);
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading what happened" rows={3} />;
  }
  const { items, more, meta } = data;
  return (
    <>
      {items.length > 0 ? (
        <div className="rounded-lg border">
          <TimelineList items={items} />
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">Nothing in the last {meta.days} days.</p>
      )}
      <p className="text-xs text-muted-foreground">
        {more ? "The newest" : "Everything"} from {meta.days} days: announcements, news that a rule
        links to the stock, and moves of {meta.large_move_pct}% or more. Two on one day don&apos;t
        show that one caused the other.
      </p>
      {meta.issues.length > 0 && (
        <p className="text-xs text-muted-foreground">{meta.issues.join(" ")}</p>
      )}
    </>
  );
}

/** Outside text. React shows it as it is, never as markup, and `bdi` keeps its direction to itself. */
export function TimelineList({ items }: { items: readonly TimelineItem[] }) {
  return (
    <ul aria-label="What happened" className="divide-y">
      {items.map((item) => (
        <li key={item.id} className="grid gap-0.5 px-3 py-2 text-xs">
          <p className="flex flex-wrap items-center gap-1.5 text-muted-foreground">
            <span className="rounded-sm border px-1 text-2xs">{KIND[item.kind]}</span>
            {item.synthetic && <SampleBadge label="Sample" />}
            <time dateTime={item.time ?? item.date}>
              {item.time ? formatDateTime(item.time, { zoneName: true }) : formatDate(item.date)}
            </time>
          </p>
          <p className="font-medium break-words">
            <OutsideLink href={safeUrl(item.url)}>
              <bdi>{item.title}</bdi>
            </OutsideLink>
          </p>
          <p className="break-words text-muted-foreground">
            {item.detail && (
              <>
                <bdi>{item.detail}</bdi> ·{" "}
              </>
            )}
            <bdi>{item.source}</bdi>
          </p>
        </li>
      ))}
    </ul>
  );
}
