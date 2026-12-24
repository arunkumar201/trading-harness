import { CheckIcon, CopyIcon, RotateCcwIcon } from "lucide-react";
import { memo, useState } from "react";

import { Button } from "@/components/ui/button";
import { useDisplay } from "@/lib/display";

import { AnswerActions } from "./answer-actions";
import { ResultCards } from "./cards";
import { Markdown } from "./markdown-view";
import { ProposalCard } from "./proposal-card";
import type { MessageView } from "./store";
import { resultDraft, resultProposal } from "./tool-info";
import { ToolRow } from "./tool-row";

interface MessageProps {
  message: MessageView;
  isLast: boolean;
  onRetry: (answerId: string) => void;
}

/** Drawn again only when its message object changes, which stops once an answer is finished. */
export const Message = memo(function Message({ message, isLast, onRetry }: MessageProps) {
  useDisplay(); // drawn again when the person chooses another zone or number style
  if (message.role === "user") {
    return (
      <div
        data-question
        className="ml-6 max-w-[85%] self-end rounded-lg bg-secondary px-3 py-2 break-words whitespace-pre-wrap text-secondary-foreground"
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
      {tools.length > 0 && (
        <ul aria-label="Steps" className="flex flex-col">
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
      {tools.map((tool) => {
        const proposal = resultProposal(tool);
        return (
          proposal && <ProposalCard key={tool.call_id} id={tool.call_id} proposal={proposal} />
        );
      })}
      <ResultCards tools={tools} />
      <AnswerActions tools={tools} />
      {state === "streaming" && !content && !toolRuns && (
        <p className="animate-pulse text-muted-foreground">Working on it…</p>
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
              size="xs"
              variant="ghost"
              className="text-muted-foreground"
              onClick={() => onRetry(message.id)}
            >
              <RotateCcwIcon aria-hidden />
              Answer again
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
      size="xs"
      variant="ghost"
      className="text-muted-foreground"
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
      {copied ? "Copied" : "Copy"}
    </Button>
  );
}

function Failure({ message, onRetry }: Pick<MessageProps, "message" | "onRetry">) {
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
