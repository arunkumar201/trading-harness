import { useId } from "react";

import type { EventLink, LinkedEvent, WorldEvent } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { formatDateTime, formatQuantity } from "@/lib/format";
import { safeUrl } from "@/lib/safe-url";

import { EventImpacts } from "./event-impacts";
import { CATEGORY_LABELS, countryName, SEVERITY_LABELS } from "./event-text";
import { AskButton, Row } from "./row";
import { StockButton } from "./stock-button";

const SEVERITY_CLASS: Record<WorldEvent["severity"], string> = {
  high: "font-semibold text-destructive",
  medium: "font-semibold text-foreground",
  low: "",
  unknown: "",
};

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

interface RowProps {
  tag: string | null;
  sample: string | null;
}

/** A headline, in the words of whoever wrote it. */
export function HeadlineRow({ event, tag, sample }: RowProps & { event: WorldEvent }) {
  const id = useId();
  return (
    <Row tag={tag} sample={sample} action={<AskButton title={event.title} describedBy={id} />}>
      <Title id={id} title={event.title} url={event.url} />
      <ul className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
        <li className={SEVERITY_CLASS[event.severity]}>
          <span className="sr-only">Severity: </span>
          {SEVERITY_LABELS[event.severity]}
        </li>
        <li>{CATEGORY_LABELS[event.category]}</li>
        {event.country && <li>{countryName(event.country)}</li>}
        <li className="max-w-48 truncate">{event.source}</li>
        <li>
          <When at={event.occurred_at} />
        </li>
      </ul>
      <EventImpacts event={event} labelledBy={id} />
    </Row>
  );
}

/** A headline and the stocks it could touch, by rules that a person wrote. */
export function ImpactRow({ event, tag, sample }: RowProps & { event: LinkedEvent }) {
  const id = useId();
  return (
    <Row tag={tag} sample={sample} action={<AskButton title={event.title} describedBy={id} />}>
      <Title id={id} title={event.title} url={event.url} />
      <p className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
        <span>Rule, not a forecast</span>
        <bdi className="max-w-48 truncate">{event.source}</bdi>
        <When at={event.occurred_at} />
      </p>
      <ul aria-label="Links" className="mt-1 flex flex-col gap-1 border-l-2 pl-2">
        {event.links.map((link) => (
          <Link key={`${link.rule_ids.join()} ${link.direction}`} link={link} />
        ))}
      </ul>
    </Row>
  );
}

function Title({ id, title, url }: { id: string; title: string; url: string | null }) {
  return (
    <p id={id}>
      <OutsideLink href={safeUrl(url)}>
        <bdi className="font-medium break-words">{title}</bdi>
      </OutsideLink>
    </p>
  );
}

function When({ at }: { at: string | null }) {
  if (!at) return <span>Time not given</span>;
  return <time dateTime={at}>{formatDateTime(at, { zoneName: true })}</time>;
}

function Link({ link }: { link: EventLink }) {
  const { arrow, words } = DIRECTION[link.direction];
  const more = link.stocks_total - link.stocks.length;
  const source = safeUrl(link.source);
  return (
    <li>
      <p className="flex flex-wrap items-baseline gap-x-2">
        <span>
          <span aria-hidden>{arrow} </span>
          {words}
        </span>
        {link.stocks.map((stock) => (
          <StockButton key={stock} symbol={stock} />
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
