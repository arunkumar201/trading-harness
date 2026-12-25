import { create } from "zustand";

import type { ChatAttachment, ChatMessage, ChatToolCall } from "@/api/types";
import { personalKey } from "@/lib/belongings";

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
  attachments?: ChatAttachment[] | undefined;
  /** Set on a failed answer when an order may have gone through before it failed. */
  mayHaveTraded: boolean;
}

interface ChatState {
  conversationId: string | null;
  /** A finished message keeps its identity, so only the one that streams is drawn again. */
  messages: MessageView[];
  running: boolean;
  /** Written while an answer was coming, to be sent after it. */
  queued: { id: string; text: string; files?: ChatAttachment[] }[];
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
  queued: [],
  announcement: "",
} satisfies Partial<ChatState>;

/** Outside React, so an answer keeps arriving while its panel is closed. */
export const useChatStore = create<ChatState>()(() => ({
  ...EMPTY_CHAT,
  draft: "",
  handledDraftId: 0,
}));

const LAST_CHAT = "harness.chat";

/** The chat to open again after a reload. For this tab only, and gone when the tab closes. */
export function rememberChat(id: string | null): void {
  try {
    if (id === null) sessionStorage.removeItem(personalKey(LAST_CHAT));
    else sessionStorage.setItem(personalKey(LAST_CHAT), id);
  } catch {
    // A blocked storage only means that a reload starts an empty chat.
  }
}

export function rememberedChat(): string | null {
  try {
    return sessionStorage.getItem(personalKey(LAST_CHAT));
  } catch {
    return null;
  }
}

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
    attachments: message.attachments,
    mayHaveTraded: false,
  };
}
