import { ArrowUpIcon, SquareIcon } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { flushSync } from "react-dom";

import { useRefusal } from "@/api/roles";
import { Button } from "@/components/ui/button";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { fillCommand, matchCommands, type Command } from "./commands";
import { MessageQueue } from "./message-queue";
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

export function Composer({ onSend }: { onSend: (text: string) => boolean }) {
  const text = useChatStore((state) => state.draft);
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

  const send = () => {
    if (!(running ? queueMessage(text) : onSend(text))) return;
    change("");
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
      <form
        className="@container relative p-2"
        onSubmit={(event) => {
          event.preventDefault();
          send();
        }}
      >
        {open && <SlashMenu id={menuId} commands={matches} active={index} onPick={pick} />}
        <div className="flex flex-col gap-1 rounded-2xl border border-input bg-background p-1.5 shadow-xs transition-[border-color,box-shadow] focus-within:border-ring focus-within:ring-[3px] focus-within:ring-ring/50">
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
            className="field-sizing-content max-h-48 min-h-8 w-full min-w-0 resize-none bg-transparent px-2 py-1.5 outline-none"
          />
          <div className="flex items-center gap-2">
            <ModeName className="max-w-48 pl-2" />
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
                disabled={!text.trim()}
              >
                <ArrowUpIcon aria-hidden />
              </Button>
            )}
          </div>
        </div>
      </form>
    </>
  );
}
