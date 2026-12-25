/** After Zelvara's chat-core runtime: the one place our chat becomes an assistant-ui runtime. */
import { useExternalStoreRuntime, type ThreadMessageLike } from "@assistant-ui/react";

import { stopAnswer } from "./run";
import { useChatStore, type MessageView } from "./store";

const STATUS = {
  streaming: { type: "running" },
  done: { type: "complete", reason: "stop" },
  stopped: { type: "incomplete", reason: "cancelled" },
  failed: { type: "incomplete", reason: "error" },
} as const;

/** What the library draws from. Our own message travels along, and our components draw that. */
function convert(view: MessageView): ThreadMessageLike {
  const metadata = { custom: { view } };
  const content = [{ type: "text" as const, text: view.content }];
  return view.role === "user"
    ? { id: view.id, role: "user", content, metadata }
    : { id: view.id, role: "assistant", content, status: STATUS[view.state], metadata };
}

export function useChatRuntime(send: (text: string) => boolean) {
  const messages = useChatStore((state) => state.messages);
  const isRunning = useChatStore((state) => state.running);
  return useExternalStoreRuntime<MessageView>({
    messages,
    isRunning,
    convertMessage: convert,
    onNew: async (message) => {
      send(message.content.map((part) => (part.type === "text" ? part.text : "")).join(""));
    },
    onCancel: async () => stopAnswer(),
  });
}
