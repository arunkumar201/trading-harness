import { ApiError } from "../../client";
import type { ChatAttachment, ChatMessage, Conversation, ConversationSummary } from "../../types";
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

  rename(id: string, title: string): ConversationSummary {
    const { messages: _, ...summary } = this.find(id);
    const renamed = { ...summary, title: title.trim().replace(/\s+/g, " ").slice(0, 120) };
    this.items = this.items.map((item) => (item.id === id ? { ...item, ...renamed } : item));
    this.store.save(this.items);
    return renamed;
  }

  remove(id: string): void {
    this.find(id);
    this.items = this.items.filter((item) => item.id !== id);
    this.store.save(this.items);
  }

  /** Forgets the last question and its answer when a retry asks the same again. */
  dropLastTurn(id: string, question: string): ChatAttachment[] {
    const { messages } = this.find(id);
    const at = messages.findLastIndex(({ role }) => role === "user");
    const asked = messages[at];
    if (asked?.content !== question) return [];
    this.items = this.items.map((item) =>
      item.id === id ? { ...item, messages: messages.slice(0, at) } : item,
    );
    // Chats kept by an earlier version of the app have none.
    return asked.attachments ?? [];
  }

  list(search = ""): ConversationSummary[] {
    const words = search.trim().toLowerCase();
    const holds = ({ title, messages }: Saved) =>
      [title, ...messages.map(({ content }) => content)].some((text) =>
        text.toLowerCase().includes(words),
      );
    return this.items
      .filter((item) => !words || holds(item))
      .map(({ id, title, created_at, updated_at }) => ({
        id,
        title,
        created_at,
        updated_at,
      }));
  }

  get(id: string): Conversation {
    const { title, messages } = this.find(id);
    return {
      id,
      title,
      messages: messages.map((m) => ({ ...m, attachments: m.attachments ?? [] })),
    };
  }

  private find(id: string): Saved {
    const found = this.items.find((item) => item.id === id);
    if (!found) throw new ApiError("conversation_not_found", "This chat is no longer kept.", 404);
    return found;
  }
}
