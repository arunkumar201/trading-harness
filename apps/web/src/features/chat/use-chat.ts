import { useQueryClient } from "@tanstack/react-query";
import { useQueryState } from "nuqs";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import type { ChatAttachment } from "@/api/types";

import {
  editQuestion,
  openConversation,
  reopenChat,
  resetChat,
  retryAnswer,
  sendMessage,
} from "./run";
import { rememberChat, useChatStore } from "./store";
import { CHAT_PARAM } from "./url-params";
import { useStickToBottom } from "./use-stick-to-bottom";

const NOT_YOURS = "This chat can't be opened. It was deleted, or it belongs to someone else.";

/**
 * One chat for the docked panel and for the full page: what is open, what can be done with it, and its
 * id in the address. Only one of the two is on the screen at a time.
 */
export function useChat() {
  const api = useApi();
  const queries = useQueryClient();
  const backend = useMemo(() => ({ api, queries }), [api, queries]);
  const [openError, setOpenError] = useState<string | null>(null);
  const [asked, setAsked] = useQueryState("chat", CHAT_PARAM);
  const { viewport, onScroll, away, jump } = useStickToBottom();
  const seen = useRef<string | null | undefined>(undefined);

  // The address leads when the page opens and on Back and Forward.
  useEffect(() => {
    let shown = true;
    const { conversationId, messages } = useChatStore.getState();
    // React runs this twice in development, with the same address. Both are the opening of the page.
    const isFirst = seen.current === undefined || seen.current === asked;
    seen.current = asked;
    const failed = (error: unknown) => shown && setOpenError(errorMessage(error));
    if (asked !== null && asked !== conversationId) {
      openConversation(backend, asked).then(
        () => shown && jump(),
        (error: unknown) => {
          if (!(error instanceof ApiError && error.status === 404)) return failed(error);
          rememberChat(null);
          if (!shown) return;
          setOpenError(NOT_YOURS);
          void setAsked(null);
        },
      );
    } else if (asked === null && isFirst) {
      if (conversationId !== null) void setAsked(conversationId);
      else if (!messages.length) reopenChat(backend).then(() => shown && jump(), failed);
    } else if (asked === null && conversationId !== null) {
      resetChat();
    }
    return () => {
      shown = false;
    };
  }, [asked, backend, jump, setAsked]);

  // Everything else that opens a chat is written to the address.
  useEffect(
    () =>
      useChatStore.subscribe(({ conversationId: now }, { conversationId: before }) => {
        if (now === before) return;
        void setAsked(now, { history: now !== null && before !== null ? "push" : "replace" });
      }),
    [setAsked],
  );

  // The pressed button often goes away, and the keyboard must not be left nowhere.
  const toMessages = useCallback(() => viewport.current?.focus(), [viewport]);

  const send = useCallback(
    (text: string, files: ChatAttachment[] = []) => {
      const sent = sendMessage(backend, text, {}, files);
      if (sent) {
        setOpenError(null);
        jump();
      }
      return sent;
    },
    [backend, jump],
  );
  const pick = useCallback(
    (text: string) => {
      send(text);
      toMessages();
    },
    [send, toMessages],
  );
  const retry = useCallback(
    (answerId: string) => {
      retryAnswer(backend, answerId);
      toMessages();
    },
    [backend, toMessages],
  );
  const edit = useCallback(
    (questionId: string, text: string) => {
      editQuestion(backend, questionId, text);
      jump();
      toMessages();
    },
    [backend, jump, toMessages],
  );
  const open = useCallback(
    (id: string) => {
      setOpenError(null);
      openConversation(backend, id).then(jump, (error: unknown) =>
        setOpenError(errorMessage(error)),
      );
    },
    [backend, jump],
  );
  const startNew = useCallback(() => {
    setOpenError(null);
    resetChat();
    jump();
    toMessages();
  }, [jump, toMessages]);

  return { viewport, onScroll, away, jump, openError, send, pick, retry, edit, open, startNew };
}

export type Chat = ReturnType<typeof useChat>;
