import { HistoryIcon } from "lucide-react";
import { useState } from "react";

import { errorMessage } from "@/api/client";
import { useConversations } from "@/api/queries";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { formatDateTime } from "@/lib/format";

import { useChatStore } from "./store";

interface HistoryMenuProps {
  onOpen: (id: string) => void;
  onShowAll: () => void;
}

const SHOWN = 8;

export function HistoryMenu({ onOpen, onShowAll }: HistoryMenuProps) {
  const [open, setOpen] = useState(false);
  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <Button size="xs" variant="ghost">
          <HistoryIcon aria-hidden />
          History
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-80 w-64">
        <Conversations onOpen={onOpen} />
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={onShowAll}>Search and manage all chats</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Its own component, so the list is asked for when the menu opens and not before. */
function Conversations({ onOpen }: { onOpen: (id: string) => void }) {
  const { data, error } = useConversations();
  const currentId = useChatStore((state) => state.conversationId);
  if (!data) {
    return (
      <p role="status" className="px-2 py-1.5 text-muted-foreground">
        {error ? errorMessage(error) : "Loading earlier chats…"}
      </p>
    );
  }
  if (!data.length)
    return <p className="px-2 py-1.5 text-muted-foreground">No earlier chats yet.</p>;
  return data.slice(0, SHOWN).map((item) => (
    <DropdownMenuItem
      key={item.id}
      onSelect={() => onOpen(item.id)}
      className="flex-col items-start gap-0"
    >
      <span className="w-full truncate">{item.title || "Untitled chat"}</span>
      <span className="text-xs text-muted-foreground">
        {formatDateTime(item.updated_at)}
        {item.id === currentId && ", open now"}
      </span>
    </DropdownMenuItem>
  ));
}
