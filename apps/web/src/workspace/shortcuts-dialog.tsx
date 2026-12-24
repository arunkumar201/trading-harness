import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

import { closeDialog, useDialogs } from "./dialogs";
import { returnFocus } from "./focus-return";
import { usePreferences } from "./preferences";
import { SHORTCUTS } from "./shortcuts";

/** The list of keys. `?` opens it. */
export function ShortcutsDialog() {
  const open = useDialogs((state) => state.open === "shortcuts");
  const singleKeys = usePreferences((state) => state.singleKeys);
  return (
    <Dialog open={open} onOpenChange={(next) => !next && closeDialog()}>
      <DialogContent
        onCloseAutoFocus={returnFocus}
        className="max-h-[85dvh] overflow-y-auto sm:max-w-xl"
      >
        <DialogHeader>
          <DialogTitle>Keyboard shortcuts</DialogTitle>
          <DialogDescription>
            No key places an order. That takes Review and then a second press.
            {!singleKeys && " Single keys are off. Turn them on under Customize."}
          </DialogDescription>
        </DialogHeader>
        <Shortcuts />
      </DialogContent>
    </Dialog>
  );
}

/** Every key of the workspace. The help page shows them too. */
export function Shortcuts() {
  return (
    <>
      {SHORTCUTS.map(({ title, keys }) => (
        <section key={title} aria-label={title}>
          <h3 className="pb-1 text-xs font-medium text-muted-foreground">{title}</h3>
          <dl className="border-t">
            {keys.map(([key, does]) => (
              <div key={key} className="flex items-baseline gap-3 border-b py-1">
                <dt className="w-40 shrink-0">
                  <kbd className="rounded-sm bg-secondary px-1.5 py-0.5 font-sans text-xs">
                    {key}
                  </kbd>
                </dt>
                <dd>{does}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
    </>
  );
}
