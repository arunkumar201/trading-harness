import type { useAnnouncements, useImpacts } from "@/api/queries";
import type { EventLink } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatSession, formatDateTime } from "@/lib/format";
import { safeUrl } from "@/lib/safe-url";
import { useIntents } from "@/workspace/preferences";

import { QueryNote, Section } from "./parts";

const MOST = 3;

/** Words and an arrow, and no green or red: a rule's guess must not look like a price that moved. */
const DIRECTION: Record<EventLink["direction"], string> = {
  1: "▲ Could help",
  0: "◆ Could go either way",
  [-1]: "▼ Could weigh on it",
};

interface Props {
  ticker: string;
  impacts: ReturnType<typeof useImpacts>;
  announcements: ReturnType<typeof useAnnouncements>;
  mark: (synthetic: boolean | undefined) => boolean;
}

/** News that touches the stock. Strangers wrote these texts, so they are only ever plain text. */
export function ChangesSection({ ticker, impacts, announcements, mark }: Props) {
  const openPanel = useIntents((state) => state.openPanel);
  const { events, meta } = impacts.data ?? {};
  const told = announcements.data?.announcements;
  return (
    <Section
      title="What could change this"
      aside={
        <Button size="xs" variant="ghost" className="-mr-2" onClick={() => openPanel("news")}>
          Open news
        </Button>
      }
    >
      <p className="text-xs text-muted-foreground">
        News about {ticker}, and the risks that the technical reading lists.
      </p>
      <Heading
        title="Headlines, linked by a rule and not a forecast"
        sample={mark(meta && (meta.synthetic || meta.stocks_synthetic))}
      />
      <QueryNote query={impacts} what="linked headlines" />
      {events && !events.length && (
        <p className="text-muted-foreground">No headline links to {ticker} now.</p>
      )}
      {events && events.length > 0 && (
        <ul aria-label="Linked headlines" className="flex flex-col gap-1.5">
          {events.slice(0, MOST).map((event) => (
            <li key={event.id}>
              <p className="break-words">
                <OutsideLink href={safeUrl(event.url)}>
                  <bdi>{event.title}</bdi>
                </OutsideLink>
              </p>
              {event.links.map((link) => (
                <p
                  key={`${link.rule_ids.join()} ${link.direction}`}
                  className="text-xs break-words text-muted-foreground"
                >
                  <span className="font-medium text-foreground">{DIRECTION[link.direction]}</span>:{" "}
                  {link.reason}
                </p>
              ))}
              <p className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
                <bdi>{event.source}</bdi>
                <span>
                  {event.occurred_at
                    ? `${formatDateTime(event.occurred_at, { zoneName: true })}`
                    : "Time not given"}
                </span>
              </p>
            </li>
          ))}
        </ul>
      )}
      <Heading
        title="The company to the exchange"
        sample={mark(announcements.data?.meta.synthetic)}
      />
      <QueryNote query={announcements} what="announcements" />
      {told && !told.length && (
        <p className="text-muted-foreground">
          {announcements.data?.meta.loaded === false
            ? "No company announcements are loaded yet."
            : `No announcements by ${ticker}.`}
        </p>
      )}
      {told && told.length > 0 && (
        <ul aria-label="Newest announcements" className="flex flex-col gap-1">
          {told.slice(0, MOST).map((item, i) => (
            // Two can be the same in every field, and the list is never reordered.
            // oxlint-disable-next-line react/no-array-index-key
            <li key={i} className="flex gap-2">
              <time
                dateTime={item.date}
                className="w-20 shrink-0 text-xs leading-[1.1875rem] text-muted-foreground"
              >
                {formatSession(item.date)}
              </time>
              <bdi className="min-w-0 break-words">{item.subject}</bdi>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Heading({ title, sample }: { title: string; sample: boolean }) {
  return (
    <h4 className="flex items-center gap-2 text-xs text-muted-foreground">
      {title}
      {sample && <SampleBadge label="Sample" />}
    </h4>
  );
}
