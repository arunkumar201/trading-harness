import { cn } from "@/lib/utils";

import type { Command } from "./commands";

interface SlashMenuProps {
  id: string;
  commands: readonly Command[];
  active: number;
  onPick: (command: Command) => void;
}

export const optionId = (menuId: string, index: number): string => `${menuId}-${index}`;

const scrollToRow = (row: HTMLElement | null) => row?.scrollIntoView({ block: "nearest" });

/** The keyboard stays in the message box, which points at the active option. */
export function SlashMenu({ id, commands, active, onPick }: SlashMenuProps) {
  return (
    <div
      id={id}
      role="listbox"
      aria-label="Commands"
      className="absolute inset-x-0 bottom-full z-10 max-h-56 overflow-y-auto border-t bg-popover py-1 text-popover-foreground"
    >
      {commands.map((command, index) => (
        // The message box handles the keys.
        // oxlint-disable-next-line jsx-a11y/click-events-have-key-events
        <div
          key={command.usage}
          id={optionId(id, index)}
          ref={index === active ? scrollToRow : undefined}
          role="option"
          tabIndex={-1}
          aria-selected={index === active}
          // Keeps focus in the message box.
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => onPick(command)}
          className={cn(
            "flex cursor-pointer items-baseline gap-3 px-3 py-1 hover:bg-accent",
            index === active && "bg-accent text-accent-foreground",
          )}
        >
          <span className="shrink-0 font-medium">{command.usage}</span>
          <span className="min-w-0 truncate text-xs text-muted-foreground">{command.help}</span>
        </div>
      ))}
    </div>
  );
}
