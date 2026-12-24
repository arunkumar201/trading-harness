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
import { useChatStore } from "./store";
import type { Chat } from "./use-chat";

/** The messages and the box to write in. `wide` is the full page, which has room for more. */
export function Thread({ chat, wide = false }: { chat: Chat; wide?: boolean }) {
  const messages = useChatStore((state) => state.messages);
  const announcement = useChatStore((state) => state.announcement);
  const column = wide && "mx-auto w-full max-w-3xl";
  const { viewport, onScroll, away, jump, openError, send, pick, retry } = chat;
  const last = messages.at(-1);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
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
          <div className={cn("flex min-h-full flex-col gap-4 p-3", wide && "gap-6 sm:p-6", column)}>
            {messages.length ? (
              messages.map((message) => (
                <Message
                  key={message.id}
                  message={message}
                  isLast={message === last}
                  onRetry={retry}
                />
              ))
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
      <div className={cn("border-t bg-card", wide && "sm:px-6 sm:pb-3")}>
        <div className={cn(column)}>
          <Composer onSend={send} />
          {wide && (
            <p className="px-3 pb-2 text-xs text-muted-foreground sm:px-2">
              Paper trading only. An order, an alert or a watchlist change is made only when you
              confirm it on its card.
            </p>
          )}
        </div>
      </div>
    </div>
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
    <div className="my-auto flex flex-col gap-6 py-6">
      <div className="flex flex-col gap-1.5">
        <h2 className="text-xl font-semibold">What do you want to know?</h2>
        <p className="max-w-prose text-sm text-muted-foreground">
          {mode === "gemini"
            ? "Ask in your own words. The assistant looks things up with the app's own tools and shows each step."
            : "Ask in plain words. The app looks things up by fixed rules and shows each step."}
        </p>
        {/* A wide window has it under the list of chats. */}
        <ModeNote className="max-w-prose md:hidden" />
      </div>
      <div className="grid gap-x-8 gap-y-6 sm:grid-cols-2">
        {starterGroups(symbol, api.kind === "sample").map(({ title, questions }) => (
          <section key={title} aria-label={title}>
            <h3 className="pb-1 text-xs font-medium text-muted-foreground">{title}</h3>
            <ul className="border-t">
              {questions.map((text) => (
                <li key={text} className="border-b">
                  <button
                    type="button"
                    onClick={() => onPick(text)}
                    className="w-full rounded-xs py-2.5 text-left outline-none hover:text-primary focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {text}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
