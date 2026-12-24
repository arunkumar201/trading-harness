import { MessageSquareIcon } from "lucide-react";
import type { ReactNode } from "react";

import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { useIntents } from "@/workspace/preferences";

import { chatQuestion } from "./event-text";

/** The frame of every row: what kind it is, its words, and what goes with them. */
export function Row({
  tag,
  sample,
  children,
  action,
}: {
  /** The kind in one word. Left out where the whole list is of one kind. */
  tag: string | null;
  /** Says that this row is made up, where others beside it are not. */
  sample: string | null;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <li className="flex items-start gap-2 border-b py-1.5 pr-2 pl-3 hover:bg-accent/50">
      <div className="flex min-w-0 flex-1 flex-col gap-x-3 gap-y-0.5 @2xl:flex-row">
        {(tag ?? sample) && (
          <div className="flex shrink-0 flex-wrap items-center gap-1 self-start @2xl:w-24">
            {tag && (
              <span className="rounded-sm border px-1 text-2xs text-muted-foreground">{tag}</span>
            )}
            {sample && <SampleBadge label={sample} />}
          </div>
        )}
        <div className="min-w-0 flex-1">{children}</div>
      </div>
      {action}
    </li>
  );
}

/** Puts the headline in the chat box, in quotes. The person still presses send. */
export function AskButton({ title, describedBy }: { title: string; describedBy: string }) {
  const askInChat = useIntents((state) => state.askInChat);
  return (
    <Button
      variant="ghost"
      size="icon-xs"
      aria-label="Ask in chat"
      aria-describedby={describedBy}
      title="Ask in chat"
      onClick={() => askInChat(chatQuestion(title))}
      className="text-muted-foreground"
    >
      <MessageSquareIcon />
    </Button>
  );
}
