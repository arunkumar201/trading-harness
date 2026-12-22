import { ApiError } from "../../client";
import type { ChatMessage, Conversation, ConversationSummary } from "../../types";
import { newId } from "../ids";
import { isRecord, JsonStore } from "../storage";

const MAX_CONVERSATIONS = 20;
const MAX_MESSAGES = 100;
const TITLE_LENGTH = 60;

type Saved = Conversation & ConversationSummary;

const isMessage = (value: unknown): boolean =>
  isRecord(value) &&
  (value["role"] === "user" || value["role"] === "assistant") &&
  ["id", "content", "created_at"].every((name) => typeof value[name] === "string") &&
  Array.isArray(value["tool_calls"]) &&
  value["tool_calls"].every(isRecord);

const areConversations = (value: unknown): value is Saved[] =>
  Array.isArray(value) &&
  value.every(
    (item: unknown) =>
      isRecord(item) &&
      ["id", "title", "created_at", "updated_at"].every((name) => typeof item[name] === "string") &&
      Array.isArray(item["messages"]) &&
      item["messages"].every(isMessage),
  );

/** Past chats, the latest used first. */
export class Conversations {
  private readonly store: JsonStore<Saved[]>;
  private readonly now: () => number;
  private items: Saved[];

  constructor(storage: Storage | null, now: () => number) {
    this.store = new JsonStore(storage, "harness.sample.conversations", 1, areConversations);
    this.now = now;
    this.items = this.store.load() ?? [];
  }

  /** The conversation with this id, or a new one named after its first message. */
  open(id: string | null, firstMessage: string): string {
    if (id !== null) return this.find(id).id;
    const time = new Date(this.now()).toISOString();
    const title = firstMessage.trim().replace(/\s+/g, " ").slice(0, TITLE_LENGTH) || "New chat";
    const item = { id: newId("chat"), title, created_at: time, updated_at: time, messages: [] };
    this.items = [item, ...this.items].slice(0, MAX_CONVERSATIONS);
    return item.id;
  }

  add(id: string, message: Omit<ChatMessage, "id" | "created_at">): string {
    const created_at = new Date(this.now()).toISOString();
    const added = { ...message, id: newId("msg"), created_at };
    const current = this.items.find((item) => item.id === id);
    // It may have been dropped to make room while this answer was being written.
    if (!current) return added.id;
    const next = {
      ...current,
      updated_at: created_at,
      messages: [...current.messages, added].slice(-MAX_MESSAGES),
    };
    this.items = [next, ...this.items.filter((item) => item !== current)];
    this.store.save(this.items);
    return added.id;
  }

  list(): ConversationSummary[] {
    return this.items.map(({ id, title, created_at, updated_at }) => ({
      id,
      title,
      created_at,
      updated_at,
    }));
  }

  get(id: string): Conversation {
    const { title, messages } = this.find(id);
    return { id, title, messages: [...messages] };
  }

  private find(id: string): Saved {
    const found = this.items.find((item) => item.id === id);
    if (!found) throw new ApiError("conversation_not_found", "This chat is no longer kept.", 404);
    return found;
  }
}
