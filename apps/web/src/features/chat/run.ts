import type { QueryClient } from "@tanstack/react-query";

import { ApiError, errorMessage, isAbort, type ChatQuestion, type HarnessApi } from "@/api/client";
import { keys, refreshBacktests } from "@/api/queries";
import type { ChatAttachment, ChatEvent } from "@/api/types";

import { clearFiles, restoreFiles } from "./files";
import {
  EMPTY_CHAT,
  fromSaved,
  localId,
  rememberChat,
  rememberedChat,
  updateMessage,
  useChatStore,
} from "./store";
import type { MessageView, ToolCallView } from "./store";
import {
  changesAccount,
  changesBacktests,
  mayHaveTraded,
  resultDraft,
  resultProposal,
} from "./tool-info";

export interface Backend {
  api: HarnessApi;
  queries: QueryClient;
}

interface Run {
  controller: AbortController;
  answerId: string;
  backend: Backend;
  /** Text that has arrived and is not drawn yet. */
  buffer: string;
  cancelFlush: (() => void) | null;
}

const ENDED_EARLY = "The answer stopped before it was finished.";
const HIDDEN_FLUSH_MS = 250;

let current: Run | null = null;
let loading = 0;

/** Sends a message. Returns false when there is nothing to send or an answer is still coming. */
export function sendMessage(
  backend: Backend,
  input: string,
  again: Pick<ChatQuestion, "retry" | "replaces"> = {},
  attachments: ChatAttachment[] = [],
): boolean {
  const text = input.trim();
  if (!text || current) return false;
  loading += 1;
  const answer = newMessage("assistant", "", "streaming");
  const run: Run = {
    controller: new AbortController(),
    answerId: answer.id,
    backend,
    buffer: "",
    cancelFlush: null,
  };
  current = run;
  useChatStore.setState(({ messages }) => ({
    messages: [...messages, { ...newMessage("user", text, "done"), attachments }, answer],
    running: true,
    announcement: "",
  }));
  const ids = attachments.map(({ id }) => id);
  void consume(run, backend.api, text, again, ids);
  return true;
}

const MOST_QUEUED = 5;

/** Keeps a question until the answer that is coming has ended. False when there is no room. */
export function queueMessage(input: string, files: ChatAttachment[] = []): boolean {
  const text = input.trim();
  const { queued } = useChatStore.getState();
  if (!text || queued.length >= MOST_QUEUED) return false;
  useChatStore.setState({ queued: [...queued, { id: localId(), text, files }] });
  return true;
}

/**
 * Sends the next one after an answer that went well. After one that failed or was stopped, they go
 * back to the box, so that nothing is sent that the person may no longer want.
 */
function sendQueued(backend: Backend, state: "done" | "stopped" | "failed"): void {
  const { queued, draft } = useChatStore.getState();
  const [next, ...rest] = queued;
  if (!next) return;
  if (state === "done") {
    useChatStore.setState({ queued: rest });
    sendMessage(backend, next.text, {}, next.files);
  } else {
    const texts = [...queued.map((item) => item.text), draft].filter(Boolean);
    useChatStore.setState({ queued: [], draft: texts.join("\n") });
    restoreFiles(queued.flatMap((item) => item.files ?? []));
  }
}

export function stopAnswer(): void {
  if (!current) return;
  const run = current;
  finish(run, "stopped", null);
  run.controller.abort();
}

/** Sends the question of an answer again. The new answer takes the place of the first, also in the kept chat. */
export function retryAnswer(backend: Backend, answerId: string): void {
  if (current) return;
  const { messages } = useChatStore.getState();
  const at = messages.findIndex((message) => message.id === answerId);
  const question = messages[at - 1];
  if (question?.role !== "user") return;
  useChatStore.setState({ messages: messages.toSpliced(at - 1, 2) });
  sendMessage(backend, question.content, { retry: true }, question.attachments);
}

/** Sends the last question again with other words. It and its answer take the place of the first. */
export function editQuestion(backend: Backend, questionId: string, input: string): void {
  const text = input.trim();
  if (current || !text) return;
  const { messages } = useChatStore.getState();
  const at = messages.findIndex((message) => message.id === questionId);
  const question = messages[at];
  if (question?.role !== "user") return;
  useChatStore.setState({ messages: messages.slice(0, at) });
  sendMessage(backend, text, { replaces: question.content }, question.attachments);
}

/**
 * Clears the screen for whoever has just signed in. The chat that was open comes back only when the
 * backend says that it is theirs.
 */
export function clearChatForSignIn(): void {
  stopAnswer();
  loading += 1;
  clearFiles();
  useChatStore.setState({ ...EMPTY_CHAT, draft: "" });
}

/** An empty chat. Call it on sign-out too, so the next person doesn't see this one. */
export function resetChat(): void {
  stopAnswer();
  loading += 1;
  rememberChat(null);
  useChatStore.setState(EMPTY_CHAT);
}

/** Opens the chat that was open before a reload. Does nothing once this page has a chat. */
export async function reopenChat(backend: Backend): Promise<void> {
  const id = rememberedChat();
  const { conversationId, messages } = useChatStore.getState();
  if (id === null || conversationId !== null || messages.length) return;
  try {
    await openConversation(backend, id);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 404) throw error;
    rememberChat(null); // it was deleted, so there is nothing to tell
  }
}

export async function openConversation({ api, queries }: Backend, id: string): Promise<void> {
  const ticket = ++loading;
  // The person may have sent something or picked another chat by the time this ends.
  const stale = () => ticket !== loading;
  const conversation = await queries
    .fetchQuery({
      queryKey: keys.conversation(id),
      queryFn: ({ signal }) => api.getConversation(id, { signal }),
      staleTime: 0,
    })
    .catch((error: unknown) => {
      if (stale()) return null;
      throw error;
    });
  if (!conversation || stale()) return;
  stopAnswer();
  rememberChat(conversation.id);
  useChatStore.setState({
    ...EMPTY_CHAT,
    conversationId: conversation.id,
    messages: conversation.messages.map(fromSaved),
  });
}

function newMessage(
  role: MessageView["role"],
  content: string,
  state: MessageView["state"],
): MessageView {
  return {
    id: localId(),
    role,
    content,
    tools: [],
    attachments: [],
    state,
    error: null,
    mayHaveTraded: false,
  };
}

async function consume(
  run: Run,
  api: HarnessApi,
  message: string,
  again: Pick<ChatQuestion, "retry" | "replaces">,
  ids: string[],
): Promise<void> {
  try {
    const { conversationId: conversation_id } = useChatStore.getState();
    const { signal } = run.controller;
    // With no chat yet, the first try never reached the backend.
    const question = {
      conversation_id,
      message,
      ...(conversation_id === null ? {} : again),
      ...(ids.length ? { attachment_ids: ids } : {}),
    };
    for await (const event of api.streamChat(question, { signal })) {
      if (current !== run) return;
      if (event.type === "done") return finish(run, "done", null);
      if (event.type === "error") return finish(run, "failed", event.message);
      apply(run, event);
    }
    finish(run, "failed", ENDED_EARLY);
  } catch (error) {
    if (isAbort(error)) finish(run, "stopped", null);
    else finish(run, "failed", errorMessage(error));
  }
}

function apply(run: Run, event: Exclude<ChatEvent, { type: "done" | "error" }>): void {
  if (event.type === "token") {
    run.buffer += event.text;
    run.cancelFlush ??= scheduleFlush(() => flush(run));
    return;
  }
  flush(run);
  if (event.type === "conversation") {
    rememberChat(event.id);
    useChatStore.setState({ conversationId: event.id });
  } else if (event.type === "tool_start") {
    const { call_id, name, arguments: args } = event;
    const tool: ToolCallView = {
      call_id,
      name,
      arguments: args,
      state: "running",
      result: null,
      error: null,
    };
    // Text from before and after a tool call are separate paragraphs.
    updateMessage(run.answerId, (message) => ({
      ...message,
      content: message.content.trim() ? `${message.content.trimEnd()}\n\n` : "",
      tools: [...message.tools, tool],
    }));
  } else {
    const end: Partial<ToolCallView> = event.ok
      ? { state: "done", result: event.result }
      : { state: "failed", error: event.error };
    updateMessage(run.answerId, (message) => ({
      ...message,
      tools: message.tools.map((tool) =>
        tool.call_id === event.call_id ? { ...tool, ...end } : tool,
      ),
    }));
    refresh(run.backend.queries, event.name);
  }
}

/** At most once a frame. Browsers draw no frames in a hidden tab, so a timer does it there. */
function scheduleFlush(run: () => void): () => void {
  if (document.hidden) {
    const timer = setTimeout(run, HIDDEN_FLUSH_MS);
    return () => clearTimeout(timer);
  }
  const frame = requestAnimationFrame(run);
  return () => cancelAnimationFrame(frame);
}

function flush(run: Run): void {
  run.cancelFlush?.();
  run.cancelFlush = null;
  const text = run.buffer;
  run.buffer = "";
  if (!text) return;
  updateMessage(run.answerId, (message) => ({ ...message, content: message.content + text }));
}

function finish(run: Run, state: "done" | "stopped" | "failed", error: string | null): void {
  if (current !== run) return;
  flush(run);
  current = null;
  updateMessage(run.answerId, (message) => ({
    ...message,
    state,
    error,
    mayHaveTraded: state === "failed" && mayHaveTraded(message.tools),
    tools: message.tools.map((tool) =>
      tool.state === "running" ? { ...tool, state: "stopped" } : tool,
    ),
  }));
  const answer = useChatStore.getState().messages.find(({ id }) => id === run.answerId);
  // The server may have finished these all the same.
  for (const tool of answer?.tools ?? []) {
    if (tool.state === "stopped") refresh(run.backend.queries, tool.name);
  }
  useChatStore.setState({ running: false, announcement: announce(answer) });
  void run.backend.queries.invalidateQueries({ queryKey: keys.conversations });
  sendQueued(run.backend, state);
}

function announce(answer: MessageView | undefined): string {
  if (!answer) return "";
  if (answer.state === "failed") return `The answer failed. ${answer.error ?? ""}`;
  if (answer.state === "stopped") return "Answer stopped.";
  const summaries = answer.tools.map((tool) => tool.result?.summary ?? tool.error ?? "");
  const drafted = answer.tools.some(resultDraft)
    ? " An order draft waits for you to confirm."
    : answer.tools.some(resultProposal)
      ? " A suggested change waits for you to confirm."
      : "";
  return `Answer: ${answer.content || summaries.join(" ")}${drafted}`.replace(/[*`#|]/g, "");
}

function refresh(queries: QueryClient, toolName: string): void {
  if (changesAccount(toolName)) void queries.invalidateQueries({ queryKey: keys.account });
  if (changesBacktests(toolName)) {
    void refreshBacktests(queries);
  }
}
