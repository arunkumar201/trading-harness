import type {
  ChatAttachment,
  ChatEvent,
  ChatToolCall,
  Conversation,
  ConversationSummary,
  ToolResult,
} from "../types";
import {
  type Decode,
  flag,
  list,
  nullable,
  number,
  object,
  oneOf,
  record,
  text,
  withDefault,
} from "./decode";

export const toolResult = object<ToolResult>({
  summary: text,
  data: withDefault(record, {}),
  source: text,
  as_of: nullable(text),
  synthetic: flag,
});

export const conversationSummary = object<ConversationSummary>({
  id: text,
  title: text,
  created_at: text,
  updated_at: text,
});

export const conversationList = object<{ conversations: ConversationSummary[] }>({
  conversations: list(conversationSummary),
});

export const toolCalls = withDefault(
  list(
    object<ChatToolCall>({
      call_id: text,
      name: text,
      arguments: withDefault(record, {}),
      ok: flag,
      result: nullable(toolResult),
      error: nullable(text),
    }),
  ),
  [],
);

export const chatAttachment = object<ChatAttachment>({
  id: text,
  name: text,
  media_type: text,
  size: number,
});

export const conversation = object<Conversation>({
  id: text,
  title: text,
  messages: list(
    object({
      id: text,
      role: oneOf(["user", "assistant"]),
      content: text,
      tool_calls: toolCalls,
      created_at: text,
      attachments: withDefault<ChatAttachment[] | undefined>(list(chatAttachment), []),
    }),
  ),
});

const toolStart = object<{ call_id: string; name: string; arguments: Record<string, unknown> }>({
  call_id: text,
  name: text,
  arguments: withDefault(record, {}),
});
const toolEnd = object<{ call_id: string; name: string; ok: boolean }>({
  call_id: text,
  name: text,
  ok: flag,
});

/** The type is the SSE event name. Null for a type this version doesn't know. */
export function chatEvent(type: string, data: unknown): ChatEvent | null {
  const field = <T>(name: string, decode: Decode<T>): T => decode(record(data, type)[name], name);
  switch (type) {
    case "conversation":
      return { type, id: field("id", text) };
    case "token":
      return { type, text: field("text", text) };
    case "tool_start":
      return { type, ...toolStart(data, type) };
    case "tool_end": {
      const { call_id, name, ok } = toolEnd(data, type);
      return ok
        ? { type, call_id, name, ok, result: field("result", toolResult) }
        : { type, call_id, name, ok, error: field("error", text) };
    }
    case "done":
      return { type, message_id: field("message_id", nullable(text)) };
    case "error":
      return { type, message: field("message", text) };
    default:
      return null;
  }
}
