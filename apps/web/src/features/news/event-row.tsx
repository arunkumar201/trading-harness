import { MessageSquareIcon } from "lucide-react";
import { useId } from "react";

import type { WorldEvent } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { Button } from "@/components/ui/button";
import { formatDateTime } from "@/lib/format";
import { safeUrl } from "@/lib/safe-url";
import { useIntents } from "@/workspace/preferences";

import { EventImpacts } from "./event-impacts";
import { CATEGORY_LABELS, chatQuestion, countryName, SEVERITY_LABELS } from "./event-text";

const SEVERITY_CLASS: Record<WorldEvent["severity"], string> = {
  high: "font-semibold text-destructive",
  medium: "font-semibold text-foreground",
  low: "",
  unknown: "",
};

export function EventRow({ event }: { event: WorldEvent }) {
  const id = useId();
  const askInChat = useIntents((state) => state.askInChat);

  return (
    <li className="flex items-start gap-2 border-b py-1.5 pr-2 pl-3 hover:bg-accent">
      <div className="min-w-0 flex-1">
        <p id={id}>
          <OutsideLink href={safeUrl(event.url)}>
            <bdi className="font-medium break-words">{event.title}</bdi>
          </OutsideLink>
        </p>
        <ul className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-muted-foreground">
          <li className={SEVERITY_CLASS[event.severity]}>
            <span className="sr-only">Severity: </span>
            {SEVERITY_LABELS[event.severity]}
          </li>
          <li>{CATEGORY_LABELS[event.category]}</li>
          {event.country && <li>{countryName(event.country)}</li>}
          <li className="max-w-48 truncate">{event.source}</li>
          <li>
            {event.occurred_at ? (
              <time dateTime={event.occurred_at}>{formatDateTime(event.occurred_at)}</time>
            ) : (
              "Time not given"
            )}
          </li>
        </ul>
        <EventImpacts event={event} labelledBy={id} />
      </div>
      <Button
        variant="ghost"
        size="xs"
        aria-label="Ask in chat"
        aria-describedby={id}
        title="Ask in chat"
        onClick={() => askInChat(chatQuestion(event.title))}
        className="text-muted-foreground"
      >
        <MessageSquareIcon />
        <span className="hidden @md:inline">Ask in chat</span>
      </Button>
    </li>
  );
}
