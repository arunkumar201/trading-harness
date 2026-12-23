import { type ReactNode, useState } from "react";

import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

import { Announcements } from "./announcements";
import { Headlines } from "./headlines";
import { Impacts } from "./impacts";

const VIEWS: readonly { id: string; label: string; content: ReactNode }[] = [
  { id: "headlines", label: "Headlines", content: <Headlines /> },
  { id: "impacts", label: "Stock impacts", content: <Impacts /> },
  { id: "announcements", label: "Announcements", content: <Announcements /> },
];

/** Three lists that each ask for themselves, so one that fails leaves the others. */
export function NewsPanel() {
  const [open, setOpen] = useState("headlines");
  return (
    <div className="flex h-full min-h-0 flex-col">
      <ToggleGroup
        type="single"
        size="sm"
        aria-label="News view"
        value={open}
        // Pressing the open one again gives an empty value. One is always open here.
        onValueChange={(value) => value && setOpen(value)}
        className="w-full shrink-0 flex-wrap border-b px-1.5 py-0.5"
      >
        {VIEWS.map(({ id, label }) => (
          <ToggleGroupItem key={id} value={id} className="h-7 px-1.5 text-xs text-muted-foreground">
            {label}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <div className="min-h-0 flex-1">{VIEWS.find(({ id }) => id === open)?.content}</div>
    </div>
  );
}
