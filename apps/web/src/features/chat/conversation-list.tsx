import { EllipsisVerticalIcon, SearchIcon } from "lucide-react";
import { useDeferredValue, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { useConversations, useDeleteConversation, useRenameConversation } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { ConversationSummary } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { byAge } from "./conversation-groups";

interface ConversationListProps {
  openId: string | null;
  onOpen: (id: string) => void;
  /** The open chat was deleted, so there is nothing left to show. */
  onDeletedOpen: () => void;
}

export function ConversationList({ openId, onOpen, onDeletedOpen }: ConversationListProps) {
  const [search, setSearch] = useState("");
  const words = useDeferredValue(search.trim());
  const { data, error, refetch } = useConversations(words);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<ConversationSummary | null>(null);
  const remove = useDeleteConversation();
  const [openedAt] = useState(Date.now);
  const canChange = useRefusal("trader", "Changing a chat") === null;

  return (
    <>
      <div className="relative px-3 pb-2">
        <SearchIcon aria-hidden className="absolute top-2 left-5.5 size-4 text-muted-foreground" />
        <Input
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search your chats"
          aria-label="Search your chats"
          maxLength={100}
          className="h-8 pl-8"
        />
      </div>
      <nav aria-label="Your chats" className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {!data && error && <ErrorState error={error} onRetry={() => void refetch()} />}
        {!data && !error && <LoadingState label="Loading your chats" />}
        {data?.length === 0 && (
          <p className="px-2 py-3 text-muted-foreground">
            {words ? "No chat holds these words." : "Your chats will be listed here."}
          </p>
        )}
        {byAge(data ?? [], openedAt).map(({ title, items }) => (
          <section key={title} aria-label={title} className="pt-2">
            <h2 className="px-2 pb-1 text-xs font-medium text-muted-foreground">{title}</h2>
            <ul>
              {items.map((item) => (
                <li key={item.id}>
                  {renaming === item.id ? (
                    <Rename item={item} onEnd={() => setRenaming(null)} />
                  ) : (
                    <Row
                      item={item}
                      isOpen={item.id === openId}
                      canChange={canChange}
                      onOpen={onOpen}
                      onRename={() => setRenaming(item.id)}
                      onDelete={() => setDeleting(item)}
                    />
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </nav>
      <AlertDialog open={deleting !== null} onOpenChange={(next) => !next && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this chat?</AlertDialogTitle>
            <AlertDialogDescription>
              {deleting?.title || "Untitled chat"} is deleted for good. Orders, alerts, backtests
              and research that came from it stay.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep it</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (!deleting) return;
                const { id } = deleting;
                remove.mutate(id, {
                  onSuccess: () => id === openId && onDeletedOpen(),
                  onError: (problem) => toast.error(errorMessage(problem)),
                });
              }}
            >
              Delete chat
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

interface RowProps {
  item: ConversationSummary;
  isOpen: boolean;
  canChange: boolean;
  onOpen: (id: string) => void;
  onRename: () => void;
  onDelete: () => void;
}

function Row({ item, isOpen, canChange, onOpen, onRename, onDelete }: RowProps) {
  const name = item.title || "Untitled chat";
  return (
    <div className={cn("flex items-center rounded-md hover:bg-accent", isOpen && "bg-accent")}>
      <button
        type="button"
        aria-current={isOpen ? "page" : undefined}
        onClick={() => onOpen(item.id)}
        className="min-w-0 flex-1 rounded-md px-2 py-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span className={cn("block truncate", isOpen && "font-medium")}>{name}</span>
        <span className="text-xs text-muted-foreground">{formatDateTime(item.updated_at)}</span>
      </button>
      {canChange && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button size="icon-xs" variant="ghost" aria-label={`Options for ${name}`}>
              <EllipsisVerticalIcon aria-hidden />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={onRename}>Rename</DropdownMenuItem>
            <DropdownMenuItem onSelect={onDelete}>Delete</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}

function Rename({ item, onEnd }: { item: ConversationSummary; onEnd: () => void }) {
  const [title, setTitle] = useState(item.title);
  const rename = useRenameConversation();
  const save = () => {
    const next = title.trim();
    onEnd();
    if (!next || next === item.title) return;
    rename.mutate(
      { id: item.id, title: next },
      { onError: (problem) => toast.error(errorMessage(problem)) },
    );
  };
  return (
    <form
      className="flex gap-1 p-1"
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      <Input
        // The menu item that opened it is gone, and the name is what the person wants to type.
        // oxlint-disable-next-line jsx-a11y/no-autofocus
        autoFocus
        onFocus={(event) => event.target.select()}
        value={title}
        maxLength={120}
        aria-label="Name of the chat"
        onChange={(event) => setTitle(event.target.value)}
        onKeyDown={(event) => event.key === "Escape" && onEnd()}
        className="h-7"
      />
      <Button size="xs" type="submit" className="h-7">
        Save
      </Button>
    </form>
  );
}
