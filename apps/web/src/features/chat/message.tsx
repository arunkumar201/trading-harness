import { memo } from "react";

import { Button } from "@/components/ui/button";

import { Markdown } from "./markdown-view";
import type { MessageView } from "./store";
import { ToolRow } from "./tool-row";

interface MessageProps {
  message: MessageView;
  onRetry: (answerId: string) => void;
}

/** Drawn again only when its message object changes, which stops once an answer is finished. */
export const Message = memo(function Message({ message, onRetry }: MessageProps) {
  if (message.role === "user") {
    return (
      <div className="ml-6 self-end rounded-md bg-secondary px-2.5 py-1.5 break-words whitespace-pre-wrap text-secondary-foreground">
        <span className="sr-only">You: </span>
        {message.content}
      </div>
    );
  }
  const { content, tools, state } = message;
  const toolRuns = tools.some((tool) => tool.state === "running");
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <span className="sr-only">Answer:</span>
      {tools.length > 0 && (
        <ul aria-label="Tools used" className="border">
          {tools.map((tool) => (
            <ToolRow
              key={tool.call_id}
              tool={tool}
              // A command answers with the summary of its tool. Saying it twice only pushes the answer down.
              isSaidBelow={!!tool.result && content.includes(tool.result.summary)}
            />
          ))}
        </ul>
      )}
      {content && <Markdown text={content} />}
      {state === "streaming" && !content && !toolRuns && (
        <p className="animate-pulse text-muted-foreground">Working on it…</p>
      )}
      {state === "stopped" && (
        <p className="text-xs text-muted-foreground">You stopped this answer.</p>
      )}
      {state === "failed" && <Failure message={message} onRetry={onRetry} />}
    </div>
  );
});

function Failure({ message, onRetry }: MessageProps) {
  const traded = message.mayHaveTraded;
  return (
    <div className="flex flex-col items-start gap-1.5 border-l-2 border-destructive pl-2">
      <p className="text-destructive">{message.error}</p>
      {traded && (
        <p>
          An order may have gone through before this failed. Check your orders before you try again.
        </p>
      )}
      <Button size="xs" variant="outline" onClick={() => onRetry(message.id)}>
        {traded ? "Try again anyway" : "Try again"}
      </Button>
    </div>
  );
}
