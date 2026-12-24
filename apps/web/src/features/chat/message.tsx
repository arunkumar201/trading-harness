import { CheckIcon, CopyIcon, RotateCcwIcon } from "lucide-react";
import { memo, useState } from "react";

import { Button } from "@/components/ui/button";

import { AnswerActions } from "./answer-actions";
import { ResultCards } from "./cards";
import { Markdown } from "./markdown-view";
import { ProposalCard } from "./proposal-card";
import type { MessageView } from "./store";
import { resultDraft, resultProposal } from "./tool-info";
import { ToolSteps } from "./tool-steps";

interface MessageProps {
  message: MessageView;
  isLast: boolean;
  onRetry: (answerId: string) => void;
}

/** Drawn again only when its message object changes, which stops once an answer is finished. */
export const Message = memo(function Message({ message, isLast, onRetry }: MessageProps) {
  if (message.role === "user") {
    return (
      <div
        data-question
        className="ml-6 max-w-[85%] self-end rounded-2xl rounded-br-sm border border-border/60 bg-muted px-4 py-2.5 break-words whitespace-pre-wrap"
      >
        <span className="sr-only">You: </span>
        {message.content}
      </div>
    );
  }
  const { content, tools, state } = message;
  const toolRuns = tools.some((tool) => tool.state === "running");
  const isOver = state === "done" || state === "stopped";
  return (
    <div className="@container flex min-w-0 flex-col gap-3">
      <span className="sr-only">Answer:</span>
      {tools.length > 0 && <ToolSteps tools={tools} content={content} />}
      {content && <Markdown text={content} streaming={state === "streaming"} />}
      {tools.map((tool) => {
        const proposal = resultProposal(tool);
        return (
          proposal && <ProposalCard key={tool.call_id} id={tool.call_id} proposal={proposal} />
        );
      })}
      <ResultCards tools={tools} />
      <AnswerActions tools={tools} />
      {state === "streaming" && !content && !toolRuns && (
        <p className="flex items-center gap-2 text-muted-foreground">
          <span
            aria-hidden
            className="size-2 shrink-0 animate-pulse rounded-full bg-primary motion-reduce:animate-none"
          />
          Working on it…
        </p>
      )}
      {state === "stopped" && (
        <p className="text-xs text-muted-foreground">You stopped this answer.</p>
      )}
      {state === "failed" && <Failure message={message} onRetry={onRetry} />}
      {isOver && (
        <div className="-mt-1 flex gap-1">
          {content && <Copy text={content} />}
          {/* A second answer in its place would hide a card that waits, or was used. */}
          {isLast && !tools.some((tool) => resultDraft(tool) || resultProposal(tool)) && (
            <Button
              size="icon-xs"
              variant="ghost"
              className="text-muted-foreground"
              aria-label="Answer again"
              title="Answer again"
              onClick={() => onRetry(message.id)}
            >
              <RotateCcwIcon aria-hidden />
            </Button>
          )}
        </div>
      )}
    </div>
  );
});

function Copy({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      size="icon-xs"
      variant="ghost"
      className="text-muted-foreground"
      aria-label={copied ? "Copied" : "Copy"}
      title={copied ? "Copied" : "Copy"}
      onBlur={() => setCopied(false)}
      onClick={() => {
        // Refused outside https. Then the word on the button doesn't change.
        navigator.clipboard?.writeText(text).then(
          () => setCopied(true),
          () => {},
        );
      }}
    >
      {copied ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
    </Button>
  );
}

function Failure({ message, onRetry }: Pick<MessageProps, "message" | "onRetry">) {
  const traded = message.mayHaveTraded;
  return (
    <div className="flex flex-col items-start gap-1.5 rounded-md border border-destructive bg-destructive/10 p-3">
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
