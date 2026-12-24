import { ArrowLeftIcon, MessagesSquareIcon, PlusIcon } from "lucide-react";
import { useQueryState } from "nuqs";
import { useEffect, useMemo, useState } from "react";

import { useConversations } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useWatchSymbols } from "@/live/hooks";
import { useIntents, usePreferences } from "@/workspace/preferences";
import { PANEL_PARAM } from "@/workspace/url-params";

import { ConversationList } from "./conversation-list";
import { ModeNote } from "./mode-note";
import { useChatStore } from "./store";
import { Thread } from "./thread";
import { useAssistantView } from "./url-params";
import { useChat } from "./use-chat";

/** The assistant with the whole window: every chat on the left, the open one beside it. */
export function AssistantPage() {
  const chat = useChat();
  const { close } = useAssistantView();
  const [showList, setShowList] = useState(false);
  const id = useChatStore((state) => state.conversationId);
  const title = useConversations().data?.find((item) => item.id === id)?.title;
  useLeaveForPanels(close);
  // The top bar tells how the prices are, and it knows only while somebody follows some.
  const symbol = usePreferences((state) => state.symbol);
  const watchlist = usePreferences((state) => state.watchlist);
  useWatchSymbols(useMemo(() => [symbol, ...watchlist], [symbol, watchlist]));

  const open = (chosen: string) => {
    setShowList(false);
    if (chosen !== id) chat.open(chosen);
  };
  const startNew = () => {
    setShowList(false);
    chat.startNew();
  };

  return (
    <div className="flex h-full min-h-0 bg-card">
      {/* A wide window has the name of the app in the top bar. */}
      <h1 className="sr-only lg:hidden">Assistant</h1>
      <aside
        aria-label="Chats"
        className={cn(
          "min-h-0 w-full flex-col border-r bg-background md:flex md:w-72 md:shrink-0",
          showList ? "flex" : "hidden",
        )}
      >
        <div className="flex items-center gap-2 p-3">
          <Button size="sm" className="flex-1" onClick={startNew}>
            <PlusIcon aria-hidden />
            New chat
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="md:hidden"
            onClick={() => setShowList(false)}
          >
            Close
          </Button>
        </div>
        <ConversationList openId={id} onOpen={open} onDeletedOpen={startNew} />
        <ModeNote className="border-t p-3" />
      </aside>
      <section
        aria-label="Assistant"
        className={cn("min-w-0 flex-1 flex-col md:flex", showList ? "hidden" : "flex")}
      >
        <div className="flex h-11 shrink-0 items-center gap-2 border-b px-2 sm:px-3">
          <Button size="sm" variant="ghost" onClick={close}>
            <ArrowLeftIcon aria-hidden />
            Workspace
          </Button>
          <h2 className="min-w-0 flex-1 truncate text-sm font-medium">
            {id === null ? "New chat" : (title ?? "Chat")}
          </h2>
          <Button
            size="sm"
            variant="outline"
            className="md:hidden"
            onClick={() => setShowList(true)}
          >
            <MessagesSquareIcon aria-hidden />
            Chats
          </Button>
        </div>
        <Thread chat={chat} wide />
      </section>
    </div>
  );
}

/** "Open chart" and the like lead back to the workspace, to the panel that was asked for. */
export function useLeaveForPanels(close: () => void) {
  const [, setPanel] = useQueryState("panel", PANEL_PARAM);
  useEffect(
    () =>
      useIntents.subscribe((now, before) => {
        const isTicket = now.ticket !== null && now.ticket !== before.ticket;
        const panel = now.panel !== before.panel ? now.panel?.id : undefined;
        if (!isTicket && !panel) return;
        // Only a narrow window reads this one. A wide window has its tabs from the same press.
        void setPanel(isTicket ? "trade" : (panel ?? null));
        close();
      }),
    [close, setPanel],
  );
}
