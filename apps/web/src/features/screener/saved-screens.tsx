import { ChevronDownIcon, Trash2Icon } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { toast } from "sonner";

import { cleanName, LONGEST_NAME, sameName } from "@/api/layout";
import type { SavedScreen } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { usePreferences } from "@/workspace/preferences";
import { MOST_SCREENS } from "@/workspace/shared-settings";

import { PRESETS, SORT_KEYS, type Filters, type Sort } from "./screen";

interface Props {
  filters: Filters;
  sort: Sort;
  onOpen: (filters: Filters, sort?: Sort) => void;
}

const toScreen = (name: string, filters: Filters, sort: Sort): SavedScreen => ({
  name,
  exchange: filters.exchange,
  text: filters.text,
  sector: filters.sector,
  presets: [...filters.presets].sort(),
  sort: sort.key,
  descending: sort.descending,
});

/** Another version may have saved a filter or a column that this one doesn't have. */
function open({ exchange, text, sector, presets, ...saved }: SavedScreen): [Filters, Sort?] {
  const key = SORT_KEYS.find((item) => item === saved.sort);
  const known = PRESETS.flatMap(({ id }) => (presets.includes(id) ? id : []));
  return [{ exchange, text, sector, presets: known }, key && { key, descending: saved.descending }];
}

/** The filters and the order under a name, on every computer of the person. */
export function SavedScreens({ filters, sort, onOpen }: Props) {
  const { screens, removeScreen } = usePreferences();
  const [isOpen, setIsOpen] = useState(false);
  const now = JSON.stringify(toScreen("", filters, sort));
  const current = screens.find((screen) => {
    const [itsFilters, itsSort = sort] = open(screen);
    return JSON.stringify(toScreen("", itsFilters, itsSort)) === now;
  });

  const remove = (screen: SavedScreen) => {
    removeScreen(screen.name);
    toast(`Deleted the screen ${screen.name}`, {
      action: { label: "Undo", onClick: () => usePreferences.getState().saveScreen(screen) },
    });
  };

  return (
    <Popover open={isOpen} onOpenChange={setIsOpen}>
      <PopoverTrigger asChild>
        <Button size="xs" variant="ghost" className="max-w-40 min-w-0 text-muted-foreground">
          <span className="truncate">{current?.name ?? "Saved screens"}</span>
          <ChevronDownIcon aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" aria-label="Saved screens" className="w-72 p-0">
        {screens.length ? (
          <ul aria-label="Saved screens" className="max-h-64 overflow-y-auto border-b py-1">
            {screens.map((screen) => (
              <li key={screen.name} className="flex items-center gap-1 px-1">
                <Button
                  variant="ghost"
                  size="sm"
                  aria-current={screen === current || undefined}
                  className="min-w-0 flex-1 justify-start aria-[current]:font-semibold aria-[current]:text-primary"
                  onClick={() => {
                    onOpen(...open(screen));
                    setIsOpen(false);
                  }}
                >
                  <span className="truncate">{screen.name}</span>
                </Button>
                <Button
                  variant="ghost"
                  size="icon-xs"
                  aria-label={`Delete ${screen.name}`}
                  onClick={() => remove(screen)}
                >
                  <Trash2Icon aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="border-b px-3 py-2 text-xs text-muted-foreground">
            Choose filters and an order, and save them here to open them with one press.
          </p>
        )}
        <SaveForm
          onSave={(name) => usePreferences.getState().saveScreen(toScreen(name, filters, sort))}
        />
      </PopoverContent>
    </Popover>
  );
}

function SaveForm({ onSave }: { onSave: (name: string) => void }) {
  const id = useId();
  const screens = usePreferences((state) => state.screens);
  const [text, setText] = useState("");
  const [message, setMessage] = useState("");
  const name = cleanName(text);
  const isTaken = screens.some((screen) => sameName(screen.name, name));

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!name) return setMessage("Give the screen a name.");
    if (!isTaken && screens.length >= MOST_SCREENS) {
      return setMessage(`There is room for ${MOST_SCREENS} screens. Delete one first.`);
    }
    onSave(name);
    setText("");
    setMessage(`Saved ${name}.`);
  };

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-1.5 p-3">
      <label htmlFor={id} className="text-xs font-medium">
        Save the filters shown now as
      </label>
      <div className="flex gap-2">
        <Input
          id={id}
          value={text}
          maxLength={LONGEST_NAME}
          autoComplete="off"
          placeholder="Oversold banks"
          className="h-8"
          onChange={(event) => {
            setText(event.target.value);
            setMessage("");
          }}
        />
        <Button type="submit" size="sm">
          {isTaken ? "Replace" : "Save"}
        </Button>
      </div>
      <p role="status" className="min-h-4 text-xs text-muted-foreground">
        {message}
      </p>
    </form>
  );
}
