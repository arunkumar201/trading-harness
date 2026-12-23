import { useQueryState } from "nuqs";
import type { ReactNode } from "react";

import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

import { Announcements } from "./announcements";
import { Headlines } from "./headlines";
import { Impacts } from "./impacts";
import { NEWS_VIEWS, VIEW_PARAM, type NewsView } from "./url-params";

const VIEWS: Record<NewsView, { label: string; content: ReactNode }> = {
  headlines: { label: "Headlines", content: <Headlines /> },
  impacts: { label: "Stock impacts", content: <Impacts /> },
  announcements: { label: "Announcements", content: <Announcements /> },
};

/** Three lists that each ask for themselves, so one that fails leaves the others. */
export function NewsPanel() {
  const [open, setOpen] = useQueryState("news", VIEW_PARAM);
  return (
    <div className="flex h-full min-h-0 flex-col">
      <ToggleGroup
        type="single"
        size="sm"
        aria-label="News view"
        value={open}
        // Pressing the open one again gives an empty value. One is always open here.
        onValueChange={(value) => {
          const view = NEWS_VIEWS.find((id) => id === value);
          if (view) void setOpen(view);
        }}
        className="w-full shrink-0 flex-wrap border-b px-1.5 py-0.5"
      >
        {NEWS_VIEWS.map((id) => (
          <ToggleGroupItem key={id} value={id} className="h-7 px-1.5 text-xs text-muted-foreground">
            {VIEWS[id].label}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <div className="min-h-0 flex-1">{VIEWS[open].content}</div>
    </div>
  );
}
