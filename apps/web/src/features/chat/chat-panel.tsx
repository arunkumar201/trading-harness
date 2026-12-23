import { useQueryClient } from "@tanstack/react-query";
import { ArrowDownIcon, PlusIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useCan, useServices } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { usePreferences } from "@/workspace/preferences";

import { starters } from "./commands";
import { Composer } from "./composer";
import { HistoryMenu } from "./history-menu";
import { Message } from "./message";
import { openConversation, reopenChat, resetChat, retryAnswer, sendMessage } from "./run";
import { useChatStore } from "./store";
import { useStickToBottom } from "./use-stick-to-bottom";

export function ChatPanel() {
  const api = useApi();
  const queries = useQueryClient();
  const backend = useMemo(() => ({ api, queries }), [api, queries]);
  const messages = useChatStore((state) => state.messages);
  const announcement = useChatStore((state) => state.announcement);
  const chat = useServices().data?.chat;
  const canAsk = useCan("trader");
  const [openError, setOpenError] = useState<string | null>(null);
  const { viewport, onScroll, away, jump } = useStickToBottom();

  useEffect(() => {
    let shown = true;
    reopenChat(backend).then(
      () => shown && jump(),
      (error: unknown) => shown && setOpenError(errorMessage(error)),
    );
    return () => {
      shown = false;
    };
  }, [backend, jump]);

  const send = useCallback(
    (text: string) => {
      const sent = sendMessage(backend, text);
      if (sent) {
        setOpenError(null);
        jump();
      }
      return sent;
    },
    [backend, jump],
  );
  // The pressed button goes away in these three, and the keyboard must not be left nowhere.
  const toMessages = useCallback(() => viewport.current?.focus(), [viewport]);
  const retry = useCallback(
    (answerId: string) => {
      retryAnswer(backend, answerId);
      toMessages();
    },
    [backend, toMessages],
  );
  const start = (text: string) => {
    send(text);
    toMessages();
  };

  const open = (id: string) => {
    setOpenError(null);
    openConversation(backend, id).then(jump, (error: unknown) => setOpenError(errorMessage(error)));
  };
  const startNew = () => {
    setOpenError(null);
    resetChat();
    jump();
    toMessages();
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-1 border-b px-2 py-1">
        <span className="min-w-0 flex-1 truncate px-1 text-xs text-muted-foreground">
          {chat?.mode === "gemini" && (chat.model ?? "Gemini")}
          {chat?.mode === "commands" && "Commands only"}
        </span>
        <Button size="xs" variant="ghost" onClick={startNew} disabled={!messages.length}>
          <PlusIcon aria-hidden />
          New chat
        </Button>
        <HistoryMenu onOpen={open} />
      </div>
      {canAsk && chat?.mode === "commands" && (
        <p className="border-b px-3 py-1.5 text-xs text-muted-foreground">
          Free questions need a Gemini key on the backend. Commands work now: type / to see them.
        </p>
      )}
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
          className="flex h-full flex-col gap-3 overflow-y-auto p-3 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
        >
          {messages.length
            ? messages.map((message) => (
                <Message key={message.id} message={message} onRetry={canAsk ? retry : undefined} />
              ))
            : canAsk && <Starters mode={chat?.mode} onPick={start} />}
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
      {canAsk ? (
        <Composer onSend={send} />
      ) : (
        <p className="border-t px-3 py-2 text-muted-foreground">
          Your login only reads: you can open earlier chats, but not ask. An admin can change that.
        </p>
      )}
    </div>
  );
}

interface StartersProps {
  mode: "gemini" | "commands" | undefined;
  onPick: (text: string) => void;
}

function Starters({ mode, onPick }: StartersProps) {
  const symbol = usePreferences((state) => state.symbol);
  return (
    <div className="mt-auto flex flex-col gap-2">
      <p className="text-muted-foreground">
        Ask about prices, your paper account, news or a backtest. Each answer shows where its data
        came from.
      </p>
      <ul className="border">
        {starters(mode, symbol).map((text) => (
          <li key={text} className="border-b last:border-b-0">
            <button
              type="button"
              onClick={() => onPick(text)}
              className="w-full px-2.5 py-1.5 text-left hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset"
            >
              {text}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
