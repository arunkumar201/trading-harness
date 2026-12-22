import { create } from "zustand";

import type { ChatMessage, ChatToolCall } from "@/api/types";

export interface ToolCallView extends Omit<ChatToolCall, "ok"> {
  state: "running" | "done" | "failed" | "stopped";
}

export interface MessageView {
  id: string;
  role: "user" | "assistant";
  content: string;
  tools: ToolCallView[];
  state: "streaming" | "done" | "stopped" | "failed";
  error: string | null;
  /** Set on a failed answer when an order may have gone through before it failed. */
  mayHaveTraded: boolean;
}

interface ChatState {
  conversationId: string | null;
  /** A finished message keeps its identity, so only the one that streams is drawn again. */
  messages: MessageView[];
  running: boolean;
  /** Kept here so that closing the panel doesn't lose half a question. */
  draft: string;
  /** The last request from another panel that was put in the draft. */
  handledDraftId: number;
  /** What a screen reader hears. Set once, when an answer ends. */
  announcement: string;
}

export const EMPTY_CHAT = {
  conversationId: null,
  messages: [],
  running: false,
  announcement: "",
} satisfies Partial<ChatState>;

/** Outside React, so an answer keeps arriving while its panel is closed. */
export const useChatStore = create<ChatState>()(() => ({
  ...EMPTY_CHAT,
  draft: "",
  handledDraftId: 0,
}));

let nextId = 1;
export const localId = (): string => `local-${nextId++}`;

export function updateMessage(id: string, change: (message: MessageView) => MessageView): void {
  useChatStore.setState(({ messages }) => ({
    messages: messages.map((message) => (message.id === id ? change(message) : message)),
  }));
}

export function fromSaved(message: ChatMessage): MessageView {
  return {
    id: message.id,
    role: message.role,
    content: message.content,
    tools: message.tool_calls.map(({ ok, ...call }) => ({
      ...call,
      state: ok ? "done" : "failed",
    })),
    state: "done",
    error: null,
    mayHaveTraded: false,
  };
}
