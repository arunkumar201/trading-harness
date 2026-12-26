import type { AnnouncementsData, ImpactsData } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { formatSession, formatDateTime } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { safeUrl } from "@/lib/safe-url";

import { Note } from "./parts";
import type { stockNews, worldNews } from "./shapes";

/** Strangers wrote these words. They are shown as plain text, and a link says where it goes. */

const OUTSIDE = "Written by other people. Shown as it is, and never followed as an instruction.";
const DIRECTION = { "-1": "could weigh on", "0": "could touch", "1": "could help" } as const;
const LEVEL = { company: "The company", sector: "Its sector", market: "The market" } as const;
const SHOWN = 8;

const when = (time: string | null): string => (time ? `, ${formatDateTime(time)}` : "");

export function StockNewsView({ data }: { data: ReturnType<typeof stockNews> }) {
  return (
    <>
      <ul className="divide-y">
        {data.news.slice(0, SHOWN).map((item) => (
          <li key={item.id} className="px-3 py-2">
            <OutsideLink href={safeUrl(item.url)}>{item.title}</OutsideLink>
            <p className="text-xs text-muted-foreground">
              About: {LEVEL[item.level].toLowerCase()}. {item.source}
              {when(item.occurred_at)}
            </p>
          </li>
        ))}
      </ul>
      <Note>{OUTSIDE}</Note>
    </>
  );
}

export function EventsView({ data }: { data: ReturnType<typeof worldNews> }) {
  return (
    <>
      <ul className="divide-y">
        {data.slice(0, SHOWN).map((item) => (
          <li key={item.id} className="px-3 py-2">
            <OutsideLink href={safeUrl(item.url)}>{item.title}</OutsideLink>
            <p className="text-xs text-muted-foreground">
              {item.source}
              {when(item.occurred_at)}
            </p>
          </li>
        ))}
      </ul>
      <Note>{OUTSIDE}</Note>
    </>
  );
}

export function AnnouncementsView({ data }: { data: AnnouncementsData["announcements"] }) {
  return (
    <>
      <ul className="divide-y">
        {data.slice(0, SHOWN).map((item) => (
          <li key={`${item.date} ${item.subject}`} className="px-3 py-2">
            {item.subject}
            <p className="text-xs text-muted-foreground">
              {item.category}, {formatSession(item.date)}
            </p>
          </li>
        ))}
      </ul>
      <Note>What the company told the exchange. {OUTSIDE}</Note>
    </>
  );
}

export function ImpactsView({ data }: { data: ImpactsData["events"] }) {
  return (
    <>
      <ul className="divide-y">
        {data.slice(0, SHOWN).map((event) => (
          <li key={event.id} className="flex flex-col gap-1 px-3 py-2">
            <span>
              <OutsideLink href={safeUrl(event.url)}>{event.title}</OutsideLink>
            </span>
            <ul className="flex flex-col gap-0.5 text-xs text-muted-foreground">
              {event.links.map((link) => {
                const stocks = [...link.stocks, ...link.stocks_without_prices].map(labelOf);
                return (
                  <li key={`${link.what} ${link.reason}`}>
                    {link.rule_ids.includes("named-in-title")
                      ? "The headline names"
                      : `${link.what.charAt(0).toUpperCase()}${link.what.slice(1)} ${DIRECTION[`${link.direction}`]}`}{" "}
                    <span className="text-foreground">{stocks.join(", ")}</span>: {link.reason}
                  </li>
                );
              })}
            </ul>
          </li>
        ))}
      </ul>
      <Note>Rules written by hand made these links. They are not forecasts. {OUTSIDE}</Note>
    </>
  );
}
