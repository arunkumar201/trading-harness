import { useAnnouncements } from "@/api/queries";
import type { Announcement } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { formatDate } from "@/lib/format";
import { tickerOf } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

import { nseUrl } from "./event-text";
import { SourceLine } from "./source-line";

/** What the company on the chart told NSE. Its BSE listing is the same company. */
export function Announcements() {
  const ticker = usePreferences((state) => tickerOf(state.symbol));
  const { data, error, isRefetchError, refetch } = useAnnouncements(ticker);
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading announcements" rows={8} />
    );
  }
  const { announcements, meta } = data;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex min-h-8 shrink-0 items-center border-b">
        <SourceLine
          asOf={meta.as_of}
          badges={meta.synthetic ? ["Sample data"] : []}
          refreshFailed={isRefetchError}
        >
          <span className="font-medium text-foreground">{ticker}</span>
          <span>{meta.source}</span>
        </SourceLine>
      </div>
      <div
        role="region"
        aria-label={`Announcements by ${ticker}`}
        // Often nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        className="min-h-0 flex-1 overflow-y-auto overscroll-contain focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        {announcements.length ? (
          <ul aria-label="Announcements">
            {announcements.map((item, i) => (
              // Two announcements can be the same in every field, and the list is never reordered.
              // oxlint-disable-next-line react/no-array-index-key
              <Row key={i} item={item} />
            ))}
          </ul>
        ) : (
          <EmptyState title={`No announcements by ${ticker}`}>
            Pick another stock in the watchlist to see what that company told NSE.
          </EmptyState>
        )}
        <div className="px-3 py-2 text-xs text-muted-foreground">
          {meta.issues.map((issue) => (
            <p key={issue}>{issue}</p>
          ))}
          <p>These are the company&apos;s own words to the exchange. Nobody has checked them.</p>
        </div>
      </div>
    </div>
  );
}

/** Outside text. React shows it as it is, never as markup, and `bdi` keeps its direction to itself. */
function Row({ item }: { item: Announcement }) {
  const file = nseUrl(item.attachment);
  return (
    <li className="border-b py-1.5 pr-2 pl-3">
      <p>
        <bdi className="font-medium break-words">{item.subject}</bdi>
      </p>
      <ul className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-muted-foreground">
        <li>
          <time dateTime={item.date}>{formatDate(item.date)}</time>
        </li>
        {item.category && (
          <li className="break-words">
            <bdi>{item.category}</bdi>
          </li>
        )}
        {file && (
          <li>
            <OutsideLink href={file}>
              File on nseindia.com<span className="sr-only">: {item.subject}</span>
            </OutsideLink>
          </li>
        )}
      </ul>
    </li>
  );
}
