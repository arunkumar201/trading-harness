import { useState } from "react";

import { useImpacts } from "@/api/queries";
import type { EventLink, ImpactsData, LinkedEvent } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SymbolName } from "@/components/symbol-name";
import { formatDateTime, formatQuantity } from "@/lib/format";
import { tickerOf } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

import { BarSelect } from "./bar-select";
import { safeUrl } from "./event-text";
import { OutsideLink } from "./outside-link";
import { SourceLine } from "./source-line";

/** Words and an arrow, and no green or red: a rule's guess must not look like a price that moved. */
const DIRECTION: Record<EventLink["direction"], { arrow: string; words: string }> = {
  1: { arrow: "▲", words: "Could help" },
  0: { arrow: "◆", words: "Could go either way for" },
  [-1]: { arrow: "▼", words: "Could weigh on" },
};
const STRENGTH: Record<EventLink["strength"], string> = {
  low: "Weak link",
  medium: "Medium link",
  high: "Strong link",
};

/** Which stocks the headlines could touch, by rules that a person wrote. */
export function Impacts() {
  const ticker = usePreferences((state) => tickerOf(state.symbol));
  const [onlyThis, setOnlyThis] = useState(false);
  const { data, error, isRefetchError, refetch } = useImpacts(onlyThis ? ticker : null);
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex min-h-8 shrink-0 items-center border-b">
        <SourceLine
          asOf={data?.meta.as_of ?? null}
          badges={data ? sampleParts(data.meta) : []}
          refreshFailed={isRefetchError}
        >
          <span className="font-medium text-foreground">Rule-based links, not forecasts</span>
          {data && <span>{data.meta.source}</span>}
        </SourceLine>
        <BarSelect
          label="Stocks"
          value={onlyThis ? "one" : "all"}
          options={{ all: "All stocks", one: `Only ${ticker}` }}
          onChange={(value) => setOnlyThis(value === "one")}
        />
      </div>
      {data ? (
        <div
          role="region"
          aria-label="Stock impacts"
          // Often nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          className="min-h-0 flex-1 overflow-y-auto overscroll-contain focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
        >
          {data.events.length ? (
            <ul aria-label="Headlines and the stocks they could touch">
              {data.events.map((event) => (
                <EventImpacts key={event.id} event={event} />
              ))}
            </ul>
          ) : (
            <EmptyState title={`No headline links to ${onlyThis ? ticker : "a stock"} now`}>
              {data.meta.detail}
            </EmptyState>
          )}
          <p className="px-3 py-2 text-xs text-muted-foreground">
            {data.note} A rule about a price gives its reason for a rise. When the headline is about
            a fall, the effect turns around.
          </p>
        </div>
      ) : (
        <div className="min-h-0 flex-1">
          {error ? (
            <ErrorState error={error} onRetry={() => void refetch()} />
          ) : (
            <LoadingState label="Loading stock impacts" rows={8} />
          )}
        </div>
      )}
    </div>
  );
}

const sampleParts = (meta: ImpactsData["meta"]): string[] => [
  ...(meta.synthetic ? ["Sample headlines"] : []),
  ...(meta.stocks_synthetic ? ["Sample stocks"] : []),
];

function EventImpacts({ event }: { event: LinkedEvent }) {
  return (
    <li className="border-b py-1.5 pr-2 pl-3">
      <p>
        <OutsideLink href={safeUrl(event.url)}>
          <bdi className="font-medium break-words">{event.title}</bdi>
        </OutsideLink>
      </p>
      <p className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
        <bdi className="max-w-48 truncate">{event.source}</bdi>
        {event.occurred_at ? (
          <time dateTime={event.occurred_at}>{formatDateTime(event.occurred_at)}</time>
        ) : (
          <span>Time not given</span>
        )}
      </p>
      <ul aria-label="Links" className="mt-1 flex flex-col gap-1.5 border-l-2 pl-2">
        {event.links.map((link) => (
          <Link key={`${link.rule_ids.join()} ${link.direction}`} link={link} />
        ))}
      </ul>
    </li>
  );
}

function Link({ link }: { link: EventLink }) {
  const { arrow, words } = DIRECTION[link.direction];
  const more = link.stocks_total - link.stocks.length;
  const source = safeUrl(link.source);
  return (
    <li>
      <p className="flex flex-wrap items-baseline gap-x-2">
        <span className="font-medium">
          <span aria-hidden>{arrow} </span>
          {words}
        </span>
        {link.stocks.map((stock) => (
          <SymbolName key={stock} symbol={stock} />
        ))}
        {more > 0 && <span>and {formatQuantity(more)} more</span>}
        {link.stocks_without_prices.length > 0 && (
          <span className="text-muted-foreground">
            {link.stocks_without_prices.join(", ")} (no prices here)
          </span>
        )}
      </p>
      <p className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
        <span>{STRENGTH[link.strength]}</span>
        <span>Headline: {link.what}</span>
        <span>Rule: {link.reason}</span>
        {source && <OutsideLink href={source}>Where the rule comes from</OutsideLink>}
      </p>
    </li>
  );
}
