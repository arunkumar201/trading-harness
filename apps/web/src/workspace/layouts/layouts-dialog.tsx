import { DownloadIcon, Trash2Icon } from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

import {
  cleanName,
  currentLayout,
  LayoutError,
  LONGEST_NAME,
  readLayout,
  type Layout,
} from "./layout";
import { returnFocus } from "../focus-return";
import { openLayout } from "./open-layout";
import { closeLayouts, MOST_LAYOUTS, sameName, useLayouts, useLayoutsDialog } from "./store";

const LARGEST_FILE = 100_000;
const NO_ROOM = `There is room for ${MOST_LAYOUTS} layouts. Delete one first.`;

/** Saves the screen as it is under a name, and lists what was saved. */
export function LayoutsDialog() {
  const open = useLayoutsDialog((state) => state.open);
  return (
    <Dialog open={open} onOpenChange={(next) => useLayoutsDialog.setState({ open: next })}>
      <DialogContent onCloseAutoFocus={returnFocus}>
        <DialogHeader>
          <DialogTitle>Layouts</DialogTitle>
          <DialogDescription>
            A layout holds the open tabs, the sizes of the panels and how the chart looks. Layouts
            stay in this browser. To use one on another computer, download it and add the file
            there.
          </DialogDescription>
        </DialogHeader>
        <SaveForm />
        <SavedLayouts />
        <AddFile />
      </DialogContent>
    </Dialog>
  );
}

function SaveForm() {
  const id = useId();
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");
  const save = useLayouts((state) => state.save);
  const wanted = cleanName(name);
  const taken = useLayouts(({ saved }) => saved.some((item) => sameName(item.name, wanted)));

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!wanted) return setMessage("Give the layout a name.");
    if (!save(currentLayout(wanted))) return setMessage(NO_ROOM);
    setMessage(`Saved ${wanted}.`);
    setName("");
  };

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-1.5">
      <Label htmlFor={id}>Save this layout as</Label>
      <div className="flex gap-2">
        <Input
          id={id}
          value={name}
          maxLength={LONGEST_NAME}
          autoComplete="off"
          placeholder="Morning"
          onChange={(event) => {
            setName(event.target.value);
            setMessage("");
          }}
        />
        <Button type="submit">{taken ? "Replace" : "Save"}</Button>
      </div>
      <p role="status" className="min-h-4 text-xs text-muted-foreground">
        {message}
      </p>
    </form>
  );
}

function SavedLayouts() {
  const saved = useLayouts((state) => state.saved);
  const remove = useLayouts((state) => state.remove);
  const list = useRef<HTMLDivElement>(null);
  return (
    <div ref={list} tabIndex={-1} className="outline-none">
      {saved.length ? (
        <ul aria-label="Saved layouts" className="max-h-60 overflow-y-auto border-y">
          {saved.map((layout) => (
            <li key={layout.name} className="flex items-center gap-1 border-b py-1 last:border-b-0">
              <span className="min-w-0 flex-1 truncate">{layout.name}</span>
              <Button
                variant="outline"
                size="sm"
                aria-label={`Open ${layout.name}`}
                onClick={() => {
                  closeLayouts();
                  openLayout(layout);
                }}
              >
                Open
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Download ${layout.name}`}
                onClick={() => download(layout)}
              >
                <DownloadIcon aria-hidden />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Delete ${layout.name}`}
                onClick={() => {
                  remove(layout.name);
                  // This button is about to go, and the keyboard must not be left nowhere.
                  list.current?.focus();
                }}
              >
                <Trash2Icon aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No layouts are saved yet.</p>
      )}
    </div>
  );
}

function AddFile() {
  const id = useId();
  const [message, setMessage] = useState("");
  const save = useLayouts((state) => state.save);

  const add = async (file: File) => {
    try {
      const layout = await readFile(file);
      const taken = useLayouts.getState().saved.some((item) => sameName(item.name, layout.name));
      if (taken) {
        setMessage(`There is a layout named ${layout.name} already. Delete it first.`);
      } else setMessage(save(layout) ? `Added ${layout.name}.` : NO_ROOM);
    } catch (error) {
      setMessage(error instanceof LayoutError ? error.message : "The file could not be read.");
    }
  };

  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>Add a layout from a file</Label>
      <Input
        id={id}
        type="file"
        accept="application/json,.json"
        onChange={(event) => {
          const file = event.target.files?.[0];
          // Emptied, so choosing the same file again counts as a change.
          event.target.value = "";
          if (file) void add(file);
        }}
      />
      <p role="status" className="min-h-4 text-xs text-muted-foreground">
        {message}
      </p>
    </div>
  );
}

async function readFile(file: File): Promise<Layout> {
  if (file.size > LARGEST_FILE) throw new LayoutError("This file is too large to be a layout.");
  const text = await file.text();
  try {
    return readLayout(JSON.parse(text));
  } catch (error) {
    if (error instanceof SyntaxError) throw new LayoutError("This is not a saved layout.");
    throw error;
  }
}

function download(layout: Layout): void {
  const text = `${JSON.stringify(layout, null, 2)}\n`;
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `layout-${layout.name.replace(/[^\p{L}\p{N}]+/gu, "-")}.json`;
  link.click();
  // Some browsers start the download after the click returns.
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
