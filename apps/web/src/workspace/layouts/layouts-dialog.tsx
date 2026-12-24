import { DownloadIcon, Share2Icon, Trash2Icon, UploadIcon } from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { cleanName, LayoutError, LONGEST_NAME, readLayout, sameName } from "@/api/layout";
import {
  useChangeSharedLayouts,
  useDeleteLayout,
  useLayouts,
  useSaveLayout,
  useSharedLayouts,
} from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { Layout } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { downloadText } from "@/lib/download";
import { cn } from "@/lib/utils";

import { currentLayout } from "./layout";
import { returnFocus } from "../focus-return";
import { openLayout } from "./open-layout";
import { closeLayouts, useLayoutsDialog } from "./dialog-store";
import { SharedLayouts } from "./shared-layouts";

const LARGEST_FILE = 100_000;

/** Saves the screen as it is under a name, and lists what was saved. */
export function LayoutsDialog() {
  const open = useLayoutsDialog((state) => state.open);
  const sample = useApi().kind === "sample";
  const refusal = useRefusal("trader", "Saving a layout");
  return (
    <Dialog open={open} onOpenChange={(next) => useLayoutsDialog.setState({ open: next })}>
      <DialogContent
        className="max-h-[calc(100dvh-2rem)] overflow-y-auto"
        onCloseAutoFocus={returnFocus}
      >
        <DialogHeader>
          <DialogTitle>Layouts</DialogTitle>
          <DialogDescription>
            A layout holds which sections show, where they stand and how large they are, the open
            tabs and how the chart looks.{" "}
            {sample
              ? "With the sample market, layouts stay in this browser."
              : "Your layouts are on every computer where you sign in."}
          </DialogDescription>
        </DialogHeader>
        {refusal ? (
          <p className="text-muted-foreground">
            {refusal} How you arrange the screen is kept in this browser all the same.
          </p>
        ) : (
          <SaveForm />
        )}
        <SavedLayouts mayChange={refusal === null} />
        {!refusal && <AddFile />}
        <SharedLayouts />
      </DialogContent>
    </Dialog>
  );
}

function SaveForm() {
  const id = useId();
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");
  const saved = useLayouts().data;
  const save = useSaveLayout();
  const wanted = cleanName(name);
  const taken = saved?.some((item) => sameName(item.name, wanted));

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (save.isPending) return;
    if (!wanted) return setMessage("Give the layout a name.");
    save.mutate(currentLayout(wanted), {
      onSuccess: () => {
        setMessage(`Saved ${wanted}.`);
        setName("");
      },
      onError: (error) => setMessage(errorMessage(error)),
    });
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
        <Button type="submit" aria-disabled={save.isPending}>
          {taken ? "Replace" : "Save"}
        </Button>
      </div>
      <p role="status" className="min-h-4 text-xs text-muted-foreground">
        {message}
      </p>
    </form>
  );
}

function SavedLayouts({ mayChange }: { mayChange: boolean }) {
  const { data: saved, error, refetch } = useLayouts();
  const remove = useDeleteLayout();
  const canShare = useApi().kind === "api";
  const shared = useSharedLayouts().data;
  const share = useChangeSharedLayouts();
  const problem = share.error ?? remove.error;
  const [message, setMessage] = useState("");
  const isShared = ({ name }: Layout) =>
    shared?.some((item) => item.is_mine && sameName(item.layout.name, name));
  const list = useRef<HTMLDivElement>(null);

  if (!saved) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading your layouts" rows={2} />;
  }
  return (
    <div ref={list} tabIndex={-1} className="outline-none">
      {problem && (
        <p role="alert" className="pb-1 text-xs text-destructive">
          {errorMessage(problem)}
        </p>
      )}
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
              {mayChange && canShare && (
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={
                    isShared(layout)
                      ? `Share ${layout.name} again, as it is now`
                      : `Share ${layout.name} with your company`
                  }
                  onClick={() => {
                    setMessage("");
                    share.mutate((api) => api.shareLayout(layout.name), {
                      onSuccess: () =>
                        setMessage(`Everyone in your company can open ${layout.name}.`),
                    });
                  }}
                >
                  <Share2Icon aria-hidden />
                </Button>
              )}
              {mayChange && (
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Delete ${layout.name}`}
                  onClick={() => {
                    // The row goes once the backend has answered, and takes this button with it.
                    list.current?.focus();
                    remove.mutate(layout.name);
                  }}
                >
                  <Trash2Icon aria-hidden />
                </Button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No layouts are saved yet.</p>
      )}
      {canShare && (
        <p role="status" className="min-h-4 pt-1.5 text-xs text-muted-foreground">
          {message}
        </p>
      )}
    </div>
  );
}

function AddFile() {
  const id = useId();
  const [message, setMessage] = useState("");
  const saved = useLayouts().data;
  const save = useSaveLayout();

  const add = async (file: File) => {
    try {
      const layout = await readFile(file);
      if (saved?.some((item) => sameName(item.name, layout.name))) {
        setMessage(`There is a layout named ${layout.name} already. Delete it first.`);
        return;
      }
      await save.mutateAsync(layout);
      setMessage(`Added ${layout.name}.`);
    } catch (error) {
      setMessage(error instanceof LayoutError ? error.message : errorMessage(error));
    }
  };

  return (
    <div className="flex flex-col gap-1.5">
      {/* The browser's own box for a file looks like nothing else here. The label presses it. */}
      <input
        id={id}
        type="file"
        accept="application/json,.json"
        disabled={!saved}
        className="peer sr-only"
        onChange={(event) => {
          const file = event.target.files?.[0];
          // Emptied, so choosing the same file again counts as a change.
          event.target.value = "";
          if (file) void add(file);
        }}
      />
      <Label
        htmlFor={id}
        className={cn(
          buttonVariants({ variant: "outline", size: "sm" }),
          "cursor-pointer self-start peer-focus-visible:ring-[3px] peer-focus-visible:ring-ring/50",
        )}
      >
        <UploadIcon aria-hidden />
        Add a layout from a file
      </Label>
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
  const name = `layout-${layout.name.replace(/[^\p{L}\p{N}]+/gu, "-")}.json`;
  downloadText(name, `${JSON.stringify(layout, null, 2)}\n`, "application/json");
}
