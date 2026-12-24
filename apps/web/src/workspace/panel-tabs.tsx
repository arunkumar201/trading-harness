import type { ReactNode } from "react";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useUnreadAlerts } from "@/features/alerts";
import { formatQuantity } from "@/lib/format";

import { panelTitle, PanelView, type PanelId } from "./panels";

interface PanelTabsProps<Id extends PanelId> {
  label: string;
  ids: readonly Id[];
  value: Id;
  onChange: (id: Id) => void;
  /** Buttons at the end of the row of tabs. */
  actions?: ReactNode;
}

/** Panels that share one space. Only the open one is mounted, so hidden panels cost nothing. */
export function PanelTabs<Id extends PanelId>({
  label,
  ids,
  value,
  onChange,
  actions,
}: PanelTabsProps<Id>) {
  // The kept choice can be a panel that this version doesn't have.
  const open = ids.find((id) => id === value) ?? ids[0];
  if (!open) return null;
  return (
    <Tabs
      value={open}
      onValueChange={(next) => {
        const id = ids.find((item) => item === next);
        if (id) onChange(id);
      }}
      className="h-full min-h-0 gap-0 bg-card"
    >
      <div className="flex h-8 shrink-0 items-center border-b bg-muted/20">
        <TabsList
          aria-label={label}
          variant="line"
          className="h-8! min-w-0 flex-1 justify-start gap-0 overflow-x-auto p-0"
        >
          {ids.map((id) => (
            <TabsTrigger
              key={id}
              value={id}
              data-panel={id}
              className="h-full flex-none rounded-none border-0 px-3 text-xs font-medium after:bottom-0! after:bg-primary focus-visible:ring-2 focus-visible:ring-inset data-[state=active]:text-foreground"
            >
              {panelTitle(id)}
              {id === "alerts" && <UnreadAlerts />}
            </TabsTrigger>
          ))}
        </TabsList>
        {actions && <div className="flex shrink-0 items-center gap-0.5 px-1.5">{actions}</div>}
      </div>
      <TabsContent value={open} className="min-h-0">
        <PanelView id={open} />
      </TabsContent>
    </Tabs>
  );
}

/** How many alert messages nobody has read. Nothing while there are none, or nobody can say. */
export function UnreadAlerts() {
  const unread = useUnreadAlerts();
  if (!unread) return null;
  return (
    <span className="rounded-sm bg-primary px-1 text-2xs font-semibold text-primary-foreground">
      {formatQuantity(unread)}
      <span className="sr-only"> unread</span>
    </span>
  );
}
