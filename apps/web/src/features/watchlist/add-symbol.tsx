import { SearchIcon } from "lucide-react";
import { useId, useState, type KeyboardEvent, type RefObject } from "react";

import type { Listing } from "@/api/types";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { ListingNotes, NotSynced, useListingSearch } from "./listing-search";

interface Props {
  watchlist: readonly string[];
  inputRef: RefObject<HTMLInputElement | null>;
  onPick: (symbol: string) => void;
}

/** A search box with a list of matches. Focus stays in the box, so several can be added in a row. */
export function AddSymbol({ watchlist, inputRef, onPick }: Props) {
  const listId = useId();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);

  const found = useListingSearch(text);
  const matches = found.results;
  const showing = open && text.trim() !== "";
  const current = showing ? matches[cursor] : undefined;

  const pick = (symbol: string) => {
    onPick(symbol);
    setText("");
    setCursor(0);
  };

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.nativeEvent.isComposing || !showing) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!matches.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      setCursor((cursor + step + matches.length) % matches.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (current) pick(current.symbol);
    } else if (event.key === "Escape") {
      event.stopPropagation();
      setOpen(false);
    }
  };

  return (
    <div className="min-w-0 flex-1">
      <div className="relative">
        <SearchIcon
          aria-hidden
          className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
        />
        <input
          ref={inputRef}
          type="text"
          role="combobox"
          aria-label="Add a symbol to the watchlist"
          aria-autocomplete="list"
          aria-expanded={showing && matches.length > 0}
          aria-controls={listId}
          aria-activedescendant={current ? `${listId}-${cursor}` : undefined}
          autoComplete="off"
          spellCheck={false}
          placeholder="Add symbol or company"
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            setCursor(0);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={onKeyDown}
          className="h-8 w-full bg-transparent pr-3 pl-8 outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-ring"
        />
      </div>
      {showing && (
        <div className="absolute inset-x-0 top-8 z-20 border-b bg-popover text-popover-foreground shadow-md">
          <div id={listId} role="listbox" aria-label="Matching symbols">
            {matches.map((listing, index) => (
              <Option
                key={listing.symbol}
                id={`${listId}-${index}`}
                listing={listing}
                synthetic={found.synthetic}
                active={index === cursor}
                added={watchlist.includes(listing.symbol)}
                onPick={pick}
              />
            ))}
          </div>
          {!matches.length && (
            <div role="status" className="flex items-center gap-2 px-3 py-2 text-muted-foreground">
              {found.failed ? (
                <>
                  The symbol list didn't load.
                  <Button
                    size="xs"
                    variant="outline"
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={found.retry}
                  >
                    Try again
                  </Button>
                </>
              ) : found.waiting ? (
                "Searching"
              ) : found.notSynced ? (
                <NotSynced />
              ) : (
                "No symbol or company matches."
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Option({
  id,
  listing,
  synthetic,
  active,
  added,
  onPick,
}: {
  id: string;
  listing: Listing;
  synthetic: boolean;
  active: boolean;
  added: boolean;
  onPick: (symbol: string) => void;
}) {
  return (
    <div
      id={id}
      role="option"
      tabIndex={-1}
      aria-selected={active}
      // Keeps focus in the search box, which would otherwise close this list before the click lands.
      onMouseDown={(event) => {
        event.preventDefault();
        if (event.button === 0) onPick(listing.symbol);
      }}
      className={cn(
        "flex cursor-pointer items-baseline gap-2 border-l-2 border-transparent px-2.5 py-1 hover:bg-accent",
        active && "border-primary bg-accent",
      )}
    >
      <SymbolName symbol={listing.symbol} className="shrink-0 font-semibold" />
      <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">{listing.name}</span>
      <ListingNotes listing={listing} synthetic={synthetic} />
      {added && <span className="shrink-0 text-2xs text-muted-foreground">In list</span>}
    </div>
  );
}
