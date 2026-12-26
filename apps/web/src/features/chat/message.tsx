import { CheckIcon, CopyIcon, PencilIcon, RotateCcwIcon } from "lucide-react";
import { memo, useState } from "react";

import { Button } from "@/components/ui/button";
import { useDisplay } from "@/lib/display";

import { AnswerActions } from "./answer-actions";
import { SentFiles } from "./attachment-list";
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
  /** Set only on the last question, while it may be changed. */
  onEdit?: ((questionId: string, text: string) => void) | undefined;
}

/** Drawn again only when its message object changes, which stops once an answer is finished. */
export const Message = memo(function Message(props: MessageProps) {
  useDisplay(); // drawn again when the person chooses another zone or number style
  const { message, isLast, onRetry, onEdit } = props;
  if (message.role === "user") return <Question message={message} onEdit={onEdit} />;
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

function Question({ message, onEdit }: Pick<MessageProps, "message" | "onEdit">) {
  const [text, setText] = useState<string | null>(null);
  if (text !== null && onEdit) {
    const send = () => {
      if (!text.trim()) return;
      setText(null);
      onEdit(message.id, text);
    };
    return (
      <form
        data-question
        className="ml-6 flex w-[85%] flex-col gap-2 self-end rounded-2xl border border-input bg-background p-2 focus-within:border-ring"
        onSubmit={(event) => {
          event.preventDefault();
          send();
        }}
      >
        <textarea
          // The person asked to change the words, so this is where they type.
          // oxlint-disable-next-line jsx-a11y/no-autofocus
          autoFocus
          value={text}
          maxLength={8000}
          aria-label="Your question"
          className="field-sizing-content max-h-48 min-h-8 w-full resize-none bg-transparent px-2 py-1 outline-none"
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.nativeEvent.isComposing || event.keyCode === 229) return;
            if (event.key === "Escape") {
              event.stopPropagation();
              setText(null);
            } else if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              send();
            }
          }}
        />
        <div className="flex justify-end gap-2">
          <Button type="button" size="xs" variant="ghost" onClick={() => setText(null)}>
            Cancel
          </Button>
          <Button type="submit" size="xs" disabled={!text.trim()}>
            Send
          </Button>
        </div>
      </form>
    );
  }
  return (
    <div className="ml-6 flex max-w-[85%] flex-col items-end gap-1 self-end">
      {message.attachments?.length ? <SentFiles files={message.attachments} /> : null}
      <div
        data-question
        className="max-w-full rounded-2xl rounded-br-sm border border-border/60 bg-muted px-4 py-2.5 break-words whitespace-pre-wrap"
      >
        <span className="sr-only">You: </span>
        {message.content}
      </div>
      {onEdit && (
        <Button
          size="icon-xs"
          variant="ghost"
          className="text-muted-foreground"
          aria-label="Edit question"
          title="Edit question"
          onClick={() => setText(message.content)}
        >
          <PencilIcon aria-hidden />
        </Button>
      )}
    </div>
  );
}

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
