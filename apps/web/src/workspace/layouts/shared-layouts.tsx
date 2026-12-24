import { Trash2Icon } from "lucide-react";
import { useRef, useState } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useChangeSharedLayouts, useLayouts, useSaveLayout, useSharedLayouts } from "@/api/queries";
import { useIsAdmin, useRefusal } from "@/api/roles";
import type { SharedLayout } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";

import { closeLayouts } from "./dialog-store";
import { freeName } from "./layout";
import { openLayout } from "./open-layout";

/** What colleagues shared. Opening one changes the screen and none of one's saved layouts. */
export function SharedLayouts() {
  const { data: shared, error, refetch } = useSharedLayouts();
  const saved = useLayouts().data;
  const save = useSaveLayout();
  const change = useChangeSharedLayouts();
  const isAdmin = useIsAdmin();
  const mayCopy = useRefusal("trader", "Copying a layout") === null;
  const [message, setMessage] = useState("");
  const section = useRef<HTMLElement>(null);

  if (useApi().kind === "sample") return null;

  const onError = (problem: Error) => setMessage(errorMessage(problem));
  const copy = ({ layout }: SharedLayout) => {
    if (!saved || save.isPending) return;
    const name = freeName(
      layout.name,
      saved.map((item) => item.name),
    );
    save.mutate(
      { ...layout, name },
      { onSuccess: () => setMessage(`Saved a copy as ${name}. It is yours to change.`), onError },
    );
  };
  const start = ({ id, is_start, layout }: SharedLayout) =>
    change.mutate((api) => api.setStartLayout(is_start ? null : id), {
      onSuccess: () =>
        setMessage(
          is_start
            ? "New people start with the usual screen."
            : `New people start with ${layout.name}.`,
        ),
      onError,
    });
  const remove = ({ id, layout }: SharedLayout) => {
    // The row goes once the backend has answered, and takes this button with it.
    section.current?.focus();
    change.mutate((api) => api.stopSharingLayout(id), {
      onSuccess: () => setMessage(`${layout.name} is not shared any more.`),
      onError,
    });
  };

  return (
    <section
      ref={section}
      tabIndex={-1}
      aria-labelledby="shared-layouts"
      className="flex min-w-0 flex-col gap-1.5 outline-none"
    >
      <h3 id="shared-layouts" className="text-sm font-medium">
        Shared in your company
      </h3>
      {shared ? (
        shared.length ? (
          <ul aria-labelledby="shared-layouts" className="max-h-60 overflow-y-auto border-y">
            {shared.map((item) => {
              const by = item.is_mine ? "you" : (item.made_by ?? "the owner");
              const which = `${item.layout.name} by ${by}`;
              return (
                <li
                  key={item.id}
                  className="flex flex-wrap items-center gap-1 border-b py-1 last:border-b-0"
                >
                  <div className="min-w-32 flex-1">
                    <p className="truncate">{item.layout.name}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      By {by}, {formatDate(item.shared_at)}
                    </p>
                  </div>
                  {item.is_start && <Badge variant="secondary">Start for new people</Badge>}
                  <Button
                    variant="outline"
                    size="sm"
                    aria-label={`Open ${which}`}
                    onClick={() => {
                      closeLayouts();
                      openLayout(item.layout);
                    }}
                  >
                    Open
                  </Button>
                  {mayCopy && (
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={`Make a copy of ${which}`}
                      aria-disabled={!saved || save.isPending}
                      onClick={() => copy(item)}
                    >
                      Make a copy
                    </Button>
                  )}
                  {isAdmin && (
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={
                        item.is_start
                          ? `Don’t start new people with ${which}`
                          : `Start new people with ${which}`
                      }
                      onClick={() => start(item)}
                    >
                      {item.is_start ? "Not the start" : "Make it the start"}
                    </Button>
                  )}
                  {(isAdmin || (mayCopy && item.is_mine)) && (
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Stop sharing ${which}`}
                      onClick={() => remove(item)}
                    >
                      <Trash2Icon aria-hidden />
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">Nobody has shared a layout yet.</p>
        )
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading the shared layouts" rows={2} />
      )}
      <p role="status" className="min-h-4 text-xs text-muted-foreground">
        {message}
      </p>
    </section>
  );
}
