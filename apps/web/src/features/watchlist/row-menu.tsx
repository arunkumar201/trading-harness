import { EllipsisVerticalIcon } from "lucide-react";
import { useRef } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { labelOf } from "@/lib/instrument";
import { openDrawer } from "@/workspace/drawer-store";

export type RowAction = "buy" | "sell" | "up" | "down" | "remove";

interface Props {
  symbol: string;
  tabbable: boolean;
  onAction: (symbol: string, action: RowAction) => void;
}

/** The same actions as the row's keys, for mouse and touch, and the place that teaches the keys. */
export function RowMenu({ symbol, tabbable, onAction }: Props) {
  const acted = useRef(false);
  const act = (action: RowAction) => {
    acted.current = true;
    onAction(symbol, action);
  };

  return (
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon-xs"
          tabIndex={tabbable ? 0 : -1}
          aria-label={`Actions for ${labelOf(symbol)}`}
          className="mr-1 text-muted-foreground"
        >
          <EllipsisVerticalIcon />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        onCloseAutoFocus={(event) => {
          // An action moves focus itself, to the ticket or to a row. Don't pull it back here.
          if (acted.current) event.preventDefault();
          acted.current = false;
        }}
      >
        <DropdownMenuItem onSelect={() => openDrawer("symbol", symbol)}>
          Inspect details
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <Item label="Buy" keys="B" onSelect={() => act("buy")} />
        <Item label="Sell" keys="S" onSelect={() => act("sell")} />
        <DropdownMenuSeparator />
        <Item label="Move up" keys="Alt ↑" onSelect={() => act("up")} />
        <Item label="Move down" keys="Alt ↓" onSelect={() => act("down")} />
        <DropdownMenuSeparator />
        <Item label="Remove" keys="Del" onSelect={() => act("remove")} />
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function Item({ label, keys, onSelect }: { label: string; keys: string; onSelect: () => void }) {
  return (
    <DropdownMenuItem onSelect={onSelect}>
      {label}
      <DropdownMenuShortcut aria-hidden className="tracking-normal">
        {keys}
      </DropdownMenuShortcut>
    </DropdownMenuItem>
  );
}
