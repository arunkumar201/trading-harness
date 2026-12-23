import { ArrowUpIcon, SquareIcon } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { flushSync } from "react-dom";

import { useRefusal } from "@/api/roles";
import { Button } from "@/components/ui/button";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { fillCommand, matchCommands, type Command } from "./commands";
import { stopAnswer } from "./run";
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
    if (!onSend(text)) return;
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

  if (refusal) return <p className="border-t p-3 text-muted-foreground">{refusal}</p>;

  return (
    <form
      className="relative flex items-end gap-2 border-t p-2"
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      {open && <SlashMenu id={menuId} commands={matches} active={index} onPick={pick} />}
      <textarea
        ref={box}
        rows={1}
        value={text}
        placeholder="Ask, or type / for commands"
        aria-label="Message"
        aria-autocomplete="list"
        aria-controls={open ? menuId : undefined}
        aria-activedescendant={open ? optionId(menuId, index) : undefined}
        onChange={(event) => change(event.target.value)}
        onKeyDown={onKeyDown}
        className="field-sizing-content max-h-40 min-h-8 min-w-0 flex-1 resize-none rounded-md border border-input bg-background px-2.5 py-1.5 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50"
      />
      {running ? (
        // Without the keys React turns Stop into Send during the click, and the click sends the draft.
        <Button
          key="stop"
          type="button"
          size="sm"
          variant="outline"
          onClick={() => {
            stopAnswer();
            focus();
          }}
        >
          <SquareIcon aria-hidden className="size-3 fill-current" />
          Stop
        </Button>
      ) : (
        <Button key="send" type="submit" size="icon-sm" aria-label="Send" disabled={!text.trim()}>
          <ArrowUpIcon aria-hidden />
        </Button>
      )}
    </form>
  );
}
