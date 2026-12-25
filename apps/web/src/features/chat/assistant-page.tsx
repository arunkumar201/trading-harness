import {
  ArrowLeftIcon,
  MessagesSquareIcon,
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  PlusIcon,
} from "lucide-react";
import { useQueryState } from "nuqs";
import { useEffect, useMemo, useState } from "react";

import { useConversations } from "@/api/queries";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { personalKey } from "@/lib/belongings";
import { cn } from "@/lib/utils";
import { useWatchSymbols } from "@/live/hooks";
import { useIntents, usePreferences, watchedIn } from "@/workspace/preferences";
import { PANEL_PARAM } from "@/workspace/url-params";

import { ConversationList } from "./conversation-list";
import { ModeNote } from "./mode-note";
import { useChatStore } from "./store";
import { Thread } from "./thread";
import { useAssistantView } from "./url-params";
import { useChat } from "./use-chat";

const LIST_KEY = "harness.chat-list";

/** Whether the person hid the list of chats on a wide window. Kept in this browser. */
function useCollapsedList() {
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(personalKey(LIST_KEY)) === "hidden";
    } catch {
      return false;
    }
  });
  const toggle = () => {
    setCollapsed(!collapsed);
    try {
      localStorage.setItem(personalKey(LIST_KEY), collapsed ? "shown" : "hidden");
    } catch {
      // A blocked storage only means that the list is back after a reload.
    }
  };
  return [collapsed, toggle] as const;
}

/** The assistant with the whole window: every chat on the left, the open one beside it. */
export function AssistantPage() {
  const chat = useChat();
  const { close } = useAssistantView();
  const [showList, setShowList] = useState(false);
  const [collapsed, toggleList] = useCollapsedList();
  const id = useChatStore((state) => state.conversationId);
  const title = useConversations().data?.find((item) => item.id === id)?.title;
  useLeaveForPanels(close);
  // The top bar tells how the prices are, and it knows only while somebody follows some.
  const symbol = usePreferences((state) => state.symbol);
  const watchlist = usePreferences(watchedIn);
  useWatchSymbols(useMemo(() => [symbol, ...watchlist], [symbol, watchlist]));

  const open = (chosen: string) => {
    setShowList(false);
    if (chosen !== id) chat.open(chosen);
  };
  const startNew = () => {
    setShowList(false);
    chat.startNew();
  };

  const list = (
    <>
      <div className="flex items-center gap-2 p-3">
        <Button size="sm" className="flex-1" onClick={startNew}>
          <PlusIcon aria-hidden />
          New chat
        </Button>
      </div>
      <ConversationList openId={id} onOpen={open} onDeletedOpen={startNew} />
      <ModeNote className="border-t p-3" />
    </>
  );

  return (
    <div className="flex h-full min-h-0 bg-card">
      {/* A wide window has the name of the app in the top bar. */}
      <h1 className="sr-only lg:hidden">Assistant</h1>
      <aside
        aria-label="Chats"
        className={cn(
          "hidden min-h-0 w-72 shrink-0 flex-col border-r bg-background",
          !collapsed && "md:flex",
        )}
      >
        {list}
      </aside>
      {/* On a phone the list slides in over the chat. */}
      <Sheet open={showList} onOpenChange={setShowList}>
        <SheetContent side="left" className="w-[85%] gap-0 bg-background pt-9">
          <SheetHeader className="sr-only">
            <SheetTitle>Chats</SheetTitle>
            <SheetDescription>Open an earlier chat or start a new one.</SheetDescription>
          </SheetHeader>
          {list}
        </SheetContent>
      </Sheet>
      <section aria-label="Assistant" className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-11 shrink-0 items-center gap-2 border-b px-2 sm:px-3">
          <Button
            size="icon-sm"
            variant="ghost"
            className="hidden md:inline-flex"
            aria-label={collapsed ? "Show chats" : "Hide chats"}
            title={collapsed ? "Show chats" : "Hide chats"}
            aria-expanded={!collapsed}
            onClick={toggleList}
          >
            {collapsed ? <PanelLeftOpenIcon aria-hidden /> : <PanelLeftCloseIcon aria-hidden />}
          </Button>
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
