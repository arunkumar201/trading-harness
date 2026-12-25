/** Adapted from Zelvara's chat-core message queue. See apps/web/src/vendor/zelvara. */
import { XIcon } from "lucide-react";

import { Button } from "@/components/ui/button";

import { useChatStore } from "./store";

const drop = (id: string) =>
  useChatStore.setState((now) => ({ queued: now.queued.filter((item) => item.id !== id) }));

/** The questions written while an answer was still coming. They go one at a time, in this order. */
export function MessageQueue() {
  const queued = useChatStore((state) => state.queued);
  if (!queued.length) return null;
  return (
    <ul aria-label="Waiting to be sent" className="flex flex-col gap-1 px-2 pt-2">
      {queued.map(({ id, text }) => (
        <li
          key={id}
          className="flex items-center gap-2 rounded-xl border bg-muted/50 py-1 pr-1 pl-3"
        >
          <span className="min-w-0 flex-1 truncate text-xs">{text}</span>
          <Button
            size="icon-xs"
            variant="ghost"
            aria-label={`Don't send: ${text}`}
            onClick={() => drop(id)}
          >
            <XIcon aria-hidden />
          </Button>
        </li>
      ))}
    </ul>
  );
}
