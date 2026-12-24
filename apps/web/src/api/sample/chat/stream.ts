import { errorMessage, isAbort, type ChatQuestion } from "../../client";
import type { ChatEvent, ChatToolCall } from "../../types";
import { throwIfAborted, wait } from "../async";
import { newId } from "../ids";
import { answer, type ChatBackend, type ToolAnswer } from "./answers";
import type { Conversations } from "./conversations";
import { parseCommand } from "./parse";
import { readPlain } from "./plain";

export interface ChatSetup {
  api: ChatBackend;
  conversations: Conversations;
  /** Pause between pieces of text, so an answer arrives the way a model writes it. */
  pieceMs: number;
}

/** A few words at a time, with every space and line break kept. */
const pieces = (text: string): string[] => text.match(/(?:\S+\s*){1,3}|\s+/g) ?? [];

export async function* streamChat(
  { api, conversations, pieceMs }: ChatSetup,
  request: ChatQuestion,
  signal: AbortSignal | undefined,
): AsyncGenerator<ChatEvent> {
  throwIfAborted(signal);
  const id = conversations.open(request.conversation_id, request.message);
  if (request.replaces ?? request.retry) {
    conversations.dropLastTurn(id, request.replaces ?? request.message);
  }
  conversations.add(id, { role: "user", content: request.message, tool_calls: [] });
  const toolCalls: ChatToolCall[] = [];
  let written = "";
  let finished = false;

  // Also runs when the reader stops early. A tool may have run by then, so it is kept.
  const keep = () =>
    conversations.add(id, { role: "assistant", content: written, tool_calls: toolCalls });

  try {
    yield { type: "conversation", id };
    let command = parseCommand(request.message);
    if (command.kind === "talk") {
      const { instruments } = await api.listInstruments({ signal });
      const symbols = instruments.map(({ symbol }) => symbol);
      command = readPlain(request.message, symbols) ?? command;
    }
    const reply = await answer(command, api, signal);
    let text: string;
    if ("tool" in reply) {
      const call_id = newId("call");
      yield {
        type: "tool_start",
        call_id,
        name: reply.tool.name,
        arguments: reply.tool.arguments,
      };
      const call = await runTool(reply.tool, call_id, signal);
      toolCalls.push(call.record);
      yield call.event;
      text = call.text;
    } else {
      text = reply.text;
    }
    for (const piece of pieces(text)) {
      await wait(pieceMs, signal);
      written += piece;
      yield { type: "token", text: piece };
    }
    const message_id = keep();
    finished = true;
    yield { type: "done", message_id };
  } finally {
    if (!finished && (written || toolCalls.length)) keep();
  }
}

export async function runTool(
  tool: ToolAnswer,
  call_id: string,
  signal: AbortSignal | undefined,
): Promise<{ record: ChatToolCall; event: ChatEvent; text: string }> {
  const { name } = tool;
  const base = { call_id, name, arguments: tool.arguments };
  try {
    const { result, text } = await tool.run(signal);
    return {
      record: { ...base, ok: true, result, error: null },
      event: { type: "tool_end", call_id, name, ok: true, result },
      text,
    };
  } catch (error) {
    if (isAbort(error)) throw error;
    const message = errorMessage(error);
    return {
      record: { ...base, ok: false, result: null, error: message },
      event: { type: "tool_end", call_id, name, ok: false, error: message },
      text: `That did not work. ${message}`,
    };
  }
}
