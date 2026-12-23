import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

import { panelTitle, PanelView, type PanelId } from "./panels";

interface PanelTabsProps<Id extends PanelId> {
  label: string;
  ids: readonly Id[];
  value: Id;
  onChange: (id: Id) => void;
}

/** Panels that share one space. Only the open one is mounted, so hidden panels cost nothing. */
export function PanelTabs<Id extends PanelId>({ label, ids, value, onChange }: PanelTabsProps<Id>) {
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
      <TabsList
        aria-label={label}
        variant="line"
        className="h-8! w-full justify-start gap-0 overflow-x-auto border-b p-0"
      >
        {ids.map((id) => (
          <TabsTrigger
            key={id}
            value={id}
            data-panel={id}
            className="h-full flex-none rounded-none border-0 px-3 after:bottom-0! after:bg-primary focus-visible:ring-2 focus-visible:ring-inset"
          >
            {panelTitle(id)}
          </TabsTrigger>
        ))}
      </TabsList>
      <TabsContent value={open} className="min-h-0">
        <PanelView id={open} />
      </TabsContent>
    </Tabs>
  );
}
