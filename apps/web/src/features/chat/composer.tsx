import { ArrowUpIcon, PaperclipIcon, SquareIcon } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { flushSync } from "react-dom";

import { useApi } from "@/api/context";
import { useServices } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { ChatAttachment } from "@/api/types";
import { Button } from "@/components/ui/button";
import { ACCEPT } from "@/lib/attachments";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { WaitingFiles } from "./attachment-list";
import { fillCommand, matchCommands, type Command } from "./commands";
import { addFiles, clearFiles, ONLY_FILES, ready, uploading, useFiles } from "./files";
import { MessageQueue } from "./message-queue";
import { MicButton } from "./mic-button";
import { ModeName } from "./mode-note";
import { queueMessage, stopAnswer } from "./run";
import { optionId, SlashMenu } from "./slash-menu";
import { useChatStore } from "./store";

const setDraft = (draft: string) => useChatStore.setState({ draft });

/** Takes over a question that another panel asked for, once. */
function useDraftFromOtherPanels(focus: () => void) {
  const request = useIntents((state) => state.chatDraft);
  useEffect(() => {
    if (!request || request.id === useChatStore.getState().handledDraftId) return;
    useChatStore.setState(({ draft }) => ({
      handledDraftId: request.id,
      draft: draft.trim() ? `${draft.trimEnd()}\n${request.text}` : request.text,
    }));
    focus();
  }, [request, focus]);
}

interface ComposerProps {
  onSend: (text: string, files: ChatAttachment[]) => boolean;
}

export function Composer({ onSend }: ComposerProps) {
  const api = useApi();
  const files = useFiles((state) => state.files);
  const mode = useServices().data?.chat.mode;
  const picker = useRef<HTMLInputElement>(null);
  const text = useChatStore((state) => state.draft);
  const attached = ready(files);
  const canSend = !uploading(files) && Boolean(text.trim() || attached.length);
  const running = useChatStore((state) => state.running);
  const symbol = usePreferences((state) => state.symbol);
  const box = useRef<HTMLTextAreaElement>(null);
  const [focus] = useState(() => () => box.current?.focus());
  const [active, setActive] = useState(0);
  const [closedAt, setClosedAt] = useState<string | null>(null);
  const menuId = useId();
  const refusal = useRefusal("trader", "Asking in the chat");
  useDraftFromOtherPanels(focus);

  const matches = closedAt === text ? [] : matchCommands(text);
  const open = matches.length > 0;
  const index = Math.min(active, matches.length - 1);

  const change = (value: string) => {
    setDraft(value);
    setActive(0);
    setClosedAt(null);
  };

  const pick = (command: Command) => {
    const filled = fillCommand(command, symbol);
    // The new text has to be in the box before part of it can be selected.
    flushSync(() => {
      change(filled.text);
      setClosedAt(filled.text);
    });
    box.current?.focus();
    box.current?.setSelectionRange(filled.from, filled.to);
  };

  const take = (added: FileList) => addFiles(api, Array.from(added));

  const send = () => {
    if (!canSend) return;
    const words = text.trim() || ONLY_FILES;
    if (!(running ? queueMessage(words, attached) : onSend(words, attached))) return;
    change("");
    clearFiles();
    // The Send button goes away, and the keyboard must not be left nowhere.
    focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    // Enter also confirms a word in Indian and other language keyboards. 229 is Safari's sign of it.
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    const chosen = matches[index];
    if (chosen) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : -1;
        setActive((index + step + matches.length) % matches.length);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setClosedAt(text);
        return;
      }
      if ((event.key === "Tab" || event.key === "Enter") && !event.shiftKey) {
        event.preventDefault();
        pick(chosen);
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      send();
    }
  };

  if (refusal) return <p className="p-3 text-muted-foreground">{refusal}</p>;

  return (
    <>
      <MessageQueue />
      {/* Dropping a file is a shortcut for the mouse. The keyboard has the Attach button. */}
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <form
        className="@container relative p-2"
        onSubmit={(event) => {
          event.preventDefault();
          send();
        }}
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault();
          take(event.dataTransfer.files);
        }}
      >
        {open && <SlashMenu id={menuId} commands={matches} active={index} onPick={pick} />}
        <div className="flex flex-col gap-1 rounded-2xl border border-input bg-background p-1.5 shadow-xs transition-[border-color,box-shadow] focus-within:border-ring focus-within:ring-[3px] focus-within:ring-ring/50">
          <WaitingFiles />
          <textarea
            ref={box}
            rows={1}
            value={text}
            placeholder={running ? "Write the next question" : "Ask, or type / for commands"}
            aria-label="Message"
            aria-autocomplete="list"
            aria-controls={open ? menuId : undefined}
            aria-activedescendant={open ? optionId(menuId, index) : undefined}
            onChange={(event) => change(event.target.value)}
            onKeyDown={onKeyDown}
            onPaste={(event) => {
              if (!event.clipboardData.files.length) return;
              event.preventDefault();
              take(event.clipboardData.files);
            }}
            className="field-sizing-content max-h-48 min-h-8 w-full min-w-0 resize-none bg-transparent px-2 py-1.5 outline-none"
          />
          <div className="flex items-center gap-2">
            <input
              ref={picker}
              type="file"
              multiple
              accept={ACCEPT}
              aria-label="Add files"
              tabIndex={-1}
              className="sr-only"
              onChange={(event) => {
                if (event.target.files) take(event.target.files);
                event.target.value = ""; // the same file may be picked again
              }}
            />
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              className="shrink-0 rounded-full text-muted-foreground"
              aria-label="Attach files"
              title="Attach images or documents"
              onClick={() => picker.current?.click()}
            >
              <PaperclipIcon aria-hidden />
            </Button>
            <MicButton
              onWords={(words) =>
                // Read when the words arrive: the person may have typed meanwhile.
                change([useChatStore.getState().draft.trimEnd(), words].filter(Boolean).join(" "))
              }
            />
            <ModeName className="max-w-48" />
            <span className="ml-auto truncate text-2xs text-muted-foreground @max-md:hidden">
              {running ? "Enter sends it after this answer" : "Shift+Enter for a new line"}
            </span>
            {running ? (
              // Without the keys React turns Stop into Send during the click, and the click sends the draft.
              <Button
                key="stop"
                type="button"
                size="sm"
                variant="outline"
                className="ml-auto rounded-full @md:ml-0"
                onClick={() => {
                  stopAnswer();
                  focus();
                }}
              >
                <SquareIcon aria-hidden className="size-3 fill-current" />
                Stop
              </Button>
            ) : (
              <Button
                key="send"
                type="submit"
                size="icon-sm"
                className="ml-auto rounded-full active:scale-95 @md:ml-0"
                aria-label="Send"
                disabled={!canSend}
              >
                <ArrowUpIcon aria-hidden />
              </Button>
            )}
          </div>
        </div>
        {files.length > 0 && (
          <p className="px-2 pt-1 text-2xs text-muted-foreground">
            {mode === "gemini"
              ? "Files you send go to the model provider."
              : "Files are saved with the chat but not read: no AI model is connected."}
          </p>
        )}
      </form>
    </>
  );
}
