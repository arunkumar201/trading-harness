/** Laid out after Zelvara's chat-core thread. See apps/web/src/vendor/zelvara. */
import {
  AssistantRuntimeProvider,
  MessagePrimitive,
  ThreadPrimitive,
  useAuiState,
} from "@assistant-ui/react";
import { ArrowDownIcon } from "lucide-react";

import { useApi } from "@/api/context";
import { useServices } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { usePreferences } from "@/workspace/preferences";

import { starterGroups, starters } from "./commands";
import { Composer } from "./composer";
import { FollowUps } from "./follow-ups";
import { Message } from "./message";
import { ModeNote } from "./mode-note";
import { useChatRuntime } from "./runtime";
import { useChatStore, type MessageView } from "./store";
import { isOrderTool, resultDraft, resultProposal } from "./tool-info";
import type { Chat } from "./use-chat";

/** The messages and the box to write in. `wide` is the full page, which has room for more. */
export function Thread({ chat, wide = false }: { chat: Chat; wide?: boolean }) {
  const messages = useChatStore((state) => state.messages);
  const announcement = useChatStore((state) => state.announcement);
  const column = wide && "mx-auto w-full max-w-3xl";
  const { viewport, onScroll, away, jump, openError, send, pick, retry, edit } = chat;
  const last = messages.at(-1);
  const runtime = useChatRuntime(send);
  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <ThreadPrimitive.Root className="@container flex min-h-0 flex-1 flex-col">
        {openError && (
          <p role="alert" className="border-b px-3 py-1.5 text-destructive">
            {openError}
          </p>
        )}
        <div className="relative min-h-0 flex-1">
          <div
            ref={viewport}
            onScroll={onScroll}
            role="log"
            aria-label="Messages"
            // Finished answers are announced below. Announcing each token would never stop talking.
            aria-live="off"
            // Scrolls, so the keyboard must be able to reach it.
            // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            tabIndex={0}
            // Positioned, so that text for screen readers scrolls in here and never stretches the page.
            className="relative h-full overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
          >
            <div
              className={cn("flex min-h-full flex-col gap-4 p-3", wide && "gap-6 @xl:p-6", column)}
            >
              {messages.length ? (
                <ThreadPrimitive.Messages>
                  {() => <ThreadMessage onRetry={retry} onEdit={edit} />}
                </ThreadPrimitive.Messages>
              ) : (
                <Starters wide={wide} onPick={pick} />
              )}
              {last && <FollowUps message={last} onPick={pick} />}
            </div>
          </div>
          {away && (
            <Button
              size="xs"
              variant="secondary"
              onClick={jump}
              className="absolute bottom-2 left-1/2 -translate-x-1/2 border"
            >
              <ArrowDownIcon aria-hidden />
              Jump to latest
            </Button>
          )}
        </div>
        <p role="status" className="sr-only">
          {announcement}
        </p>
        <div className={cn("border-t bg-card", wide && "@xl:px-6 @xl:pb-3")}>
          <div className={cn(column)}>
            <Composer onSend={send} />
            {wide && (
              <p className="px-3 pb-2 text-xs text-muted-foreground @xl:px-2">
                Paper trading only. An order, an alert or a watchlist change is made only when you
                confirm it on its card.
              </p>
            )}
          </div>
        </div>
      </ThreadPrimitive.Root>
    </AssistantRuntimeProvider>
  );
}

type ThreadMessageProps = Pick<Chat, "edit" | "retry">;

function ThreadMessage({
  onRetry,
  onEdit,
}: {
  onRetry: ThreadMessageProps["retry"];
  onEdit: ThreadMessageProps["edit"];
}) {
  const view = useAuiState((state) => state.message.metadata.custom.view) as MessageView;
  const isLast = useAuiState((state) => state.message.isLast);
  // The last question only, and not while its answer comes or holds something that was acted on.
  const canEdit = useChatStore(({ messages, running }) => {
    const answer = messages.at(-1);
    return (
      !running &&
      messages.at(-2)?.id === view.id &&
      view.role === "user" &&
      !answer?.tools.some(
        (tool) => resultDraft(tool) || resultProposal(tool) || isOrderTool(tool.name),
      )
    );
  });
  return (
    <MessagePrimitive.Root className="flex min-w-0 flex-col">
      <Message
        message={view}
        isLast={isLast}
        onRetry={onRetry}
        onEdit={canEdit ? onEdit : undefined}
      />
    </MessagePrimitive.Root>
  );
}

function Starters({ wide, onPick }: { wide: boolean; onPick: (text: string) => void }) {
  const api = useApi();
  const symbol = usePreferences((state) => state.symbol);
  const mode = useServices().data?.chat.mode;
  if (useRefusal("trader", "Asking in the chat")) {
    return <p className="mt-auto text-muted-foreground">You can still open and read your chats.</p>;
  }
  if (!wide) {
    return (
      <div className="mt-auto flex flex-col gap-2">
        <p className="text-muted-foreground">
          Ask about a stock, the market or your paper account. Each answer shows where its data came
          from.
        </p>
        <ul className="flex flex-wrap gap-1.5">
          {starters(symbol).map((text) => (
            <li key={text}>
              <Button
                size="xs"
                variant="outline"
                className="h-auto min-h-6 py-1 text-left whitespace-normal"
                onClick={() => onPick(text)}
              >
                {text}
              </Button>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  return (
    <div className="my-auto flex flex-col items-center gap-6 py-6 text-center">
      <div className="flex flex-col items-center gap-1.5">
        <h2 className="text-2xl font-medium tracking-tight">What do you want to know?</h2>
        <p className="max-w-prose text-sm text-muted-foreground">
          {mode === "gemini"
            ? "Ask in your own words. The assistant looks things up with the app's own tools and shows each step."
            : "Ask in plain words. The app looks things up by fixed rules and shows each step."}
        </p>
        {/* A wide window has it under the list of chats. */}
        <ModeNote className="max-w-prose md:hidden" />
      </div>
      {starterGroups(symbol, api.kind === "sample").map(({ title, questions }) => (
        <section key={title} aria-label={title} className="flex flex-col items-center gap-2">
          <h3 className="text-xs font-medium text-muted-foreground">{title}</h3>
          <ul className="flex flex-wrap justify-center gap-2">
            {questions.map((text) => (
              <li key={text}>
                <button
                  type="button"
                  onClick={() => onPick(text)}
                  className="rounded-full border border-border/60 px-3.5 py-1.5 text-left text-sm outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {text}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
