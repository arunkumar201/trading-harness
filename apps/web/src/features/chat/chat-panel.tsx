import { Maximize2Icon, PlusIcon } from "lucide-react";

import { useServices } from "@/api/queries";
import { Button } from "@/components/ui/button";

import { HistoryMenu } from "./history-menu";
import { ModeName, ModeNote } from "./mode-note";
import { useChatStore } from "./store";
import { Thread } from "./thread";
import { useAssistantView } from "./url-params";
import { useChat } from "./use-chat";

/** The assistant beside the charts. The full page shows the same chat with more room. */
export function ChatPanel() {
  const chat = useChat();
  const { open: openPage } = useAssistantView();
  const isEmpty = useChatStore((state) => !state.messages.length);
  const mode = useServices().data?.chat.mode;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-1 border-b px-2 py-1">
        <ModeName className="min-w-0 flex-1 px-1" />
        <Button
          size="xs"
          variant="ghost"
          className="ml-auto"
          onClick={chat.startNew}
          disabled={isEmpty}
        >
          <PlusIcon aria-hidden />
          New chat
        </Button>
        <HistoryMenu onOpen={chat.open} onShowAll={openPage} />
        <Button size="icon-xs" variant="ghost" aria-label="Open the full page" onClick={openPage}>
          <Maximize2Icon aria-hidden />
        </Button>
      </div>
      {isEmpty && mode === "commands" && <ModeNote className="border-b px-3 py-1.5" />}
      <Thread chat={chat} />
    </div>
  );
}
