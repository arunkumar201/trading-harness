import { ExternalLinkIcon, MessageSquareIcon } from "lucide-react";
import { useId } from "react";

import { useCan } from "@/api/queries";
import type { WorldEvent } from "@/api/types";
import { Button } from "@/components/ui/button";
import { formatDateTime } from "@/lib/format";
import { useIntents } from "@/workspace/preferences";

import { CATEGORY_LABELS, chatQuestion, safeUrl, SEVERITY_LABELS } from "./event-text";

const SEVERITY_CLASS: Record<WorldEvent["severity"], string> = {
  high: "font-semibold text-destructive",
  medium: "font-semibold text-foreground",
  low: "",
  unknown: "",
};

export function EventRow({ event }: { event: WorldEvent }) {
  const id = useId();
  const canAsk = useCan("trader");
  const askInChat = useIntents((state) => state.askInChat);
  const url = safeUrl(event.url);
  const title = <bdi className="font-medium break-words">{event.title}</bdi>;

  return (
    <li className="flex items-start gap-2 border-b py-1.5 pr-2 pl-3 hover:bg-accent">
      <div className="min-w-0 flex-1">
        <p id={id}>
          {url ? (
            <a
              href={url}
              target="_blank"
              rel="noopener noreferrer"
              className="rounded-xs underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
            >
              {title}
              <ExternalLinkIcon
                aria-hidden
                className="ml-1 inline size-3 align-baseline text-muted-foreground"
              />
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          ) : (
            title
          )}
        </p>
        <ul className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-muted-foreground">
          <li className={SEVERITY_CLASS[event.severity]}>
            <span className="sr-only">Severity: </span>
            {SEVERITY_LABELS[event.severity]}
          </li>
          <li>{CATEGORY_LABELS[event.category]}</li>
          {event.country && <li>{event.country}</li>}
          <li className="max-w-48 truncate">{event.source}</li>
          <li>
            {event.occurred_at ? (
              <time dateTime={event.occurred_at}>{formatDateTime(event.occurred_at)}</time>
            ) : (
              "Time not given"
            )}
          </li>
        </ul>
      </div>
      {canAsk && (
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
      )}
    </li>
  );
}
