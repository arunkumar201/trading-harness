import { ChevronDownIcon } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { toast } from "sonner";

import { cleanName, LONGEST_NAME, sameName } from "@/api/layout";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatQuantity } from "@/lib/format";
import { usePreferences } from "@/workspace/preferences";
import { MOST_LISTS } from "@/workspace/shared-settings";

/** The first list has no name of its own. */
const FIRST = "Main";

type Asking = "new" | "rename" | null;

/** Which watchlist shows, and adding, renaming and deleting them. */
export function ListPicker() {
  const { watchlist, watchlists, openList, setOpenList, removeList } = usePreferences();
  const [asking, setAsking] = useState<Asking>(null);
  const open = watchlists.find(({ name }) => name === openList);
  const title = open?.name ?? FIRST;

  const remove = () => {
    if (!open) return;
    const at = watchlists.indexOf(open);
    removeList(open.name);
    toast(`Deleted the watchlist ${open.name}`, {
      action: {
        label: "Undo",
        onClick: () =>
          usePreferences.setState(({ watchlists: now }) =>
            now.some(({ name }) => sameName(name, open.name))
              ? {}
              : { watchlists: now.toSpliced(at, 0, open), openList: open.name },
          ),
      },
    });
  };

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="sm"
            aria-label={`Watchlist: ${title}. Choose another`}
            className="h-8 max-w-[45%] shrink-0 gap-1 rounded-none border-r px-2 text-xs"
          >
            <span className="truncate">{title}</span>
            <ChevronDownIcon aria-hidden className="size-3" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="max-w-72">
          <DropdownMenuRadioGroup value={open?.name ?? ""} onValueChange={setOpenList}>
            {[{ name: "", symbols: watchlist }, ...watchlists].map(({ name, symbols }) => (
              <DropdownMenuRadioItem key={name} value={name}>
                <span className="truncate">{name || FIRST}</span>
                <span className="ml-auto pl-4 text-xs text-muted-foreground">
                  {formatQuantity(symbols.length)}
                </span>
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            disabled={watchlists.length >= MOST_LISTS}
            onSelect={() => setAsking("new")}
          >
            New watchlist
          </DropdownMenuItem>
          {open && (
            <>
              <DropdownMenuItem onSelect={() => setAsking("rename")}>
                Rename {open.name}
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={remove}>Delete {open.name}</DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={asking !== null} onOpenChange={(next) => !next && setAsking(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>{asking === "rename" ? `Rename ${title}` : "New watchlist"}</DialogTitle>
            <DialogDescription>
              {asking === "rename"
                ? "Its stocks stay as they are."
                : "It starts empty. Add stocks from the search box or the screener."}
            </DialogDescription>
          </DialogHeader>
          <NameForm from={asking === "rename" ? title : null} onDone={() => setAsking(null)} />
        </DialogContent>
      </Dialog>
    </>
  );
}

function NameForm({ from, onDone }: { from: string | null; onDone: () => void }) {
  const id = useId();
  const { watchlists, addList, renameList } = usePreferences();
  const [text, setText] = useState(from ?? "");
  const [problem, setProblem] = useState("");

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const name = cleanName(text);
    const others = [FIRST, ...watchlists.map((list) => list.name)].filter((item) => item !== from);
    if (!name) return setProblem("Give the watchlist a name.");
    if (others.some((item) => sameName(item, name))) {
      return setProblem(`There is a watchlist named ${name} already.`);
    }
    if (from === null) addList(name);
    else renameList(from, name);
    onDone();
  };

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-1.5">
      <Label htmlFor={id}>Name</Label>
      <div className="flex gap-2">
        <Input
          id={id}
          value={text}
          maxLength={LONGEST_NAME}
          autoComplete="off"
          placeholder="Banks"
          aria-invalid={problem ? true : undefined}
          aria-describedby={`${id}-problem`}
          onChange={(event) => {
            setText(event.target.value);
            setProblem("");
          }}
        />
        <Button type="submit">{from === null ? "Add" : "Rename"}</Button>
      </div>
      <p id={`${id}-problem`} role="alert" className="min-h-4 text-xs text-destructive">
        {problem}
      </p>
    </form>
  );
}
