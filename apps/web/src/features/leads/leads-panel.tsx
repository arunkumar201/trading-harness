import { useState } from "react";

import { LeadRecordView } from "@/features/lead-record";
import { cn } from "@/lib/utils";

import { EveningBrief } from "./evening-brief";
import { TodaysLeads } from "./today";

const VIEWS = [
  ["today", "Latest list"],
  ["brief", "Evening brief"],
  ["record", "Past leads"],
] as const;

export function LeadsPanel() {
  const [view, setView] = useState<(typeof VIEWS)[number][0]>("today");
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div role="group" aria-label="Leads view" className="flex gap-1 border-b p-2">
        {VIEWS.map(([id, label]) => (
          <button
            key={id}
            type="button"
            aria-pressed={view === id}
            onClick={() => setView(id)}
            className={cn(
              "rounded-md px-3 py-1 text-sm",
              view === id ? "bg-muted font-medium" : "text-muted-foreground",
            )}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        {view === "today" ? (
          <TodaysLeads />
        ) : view === "brief" ? (
          <EveningBrief />
        ) : (
          <LeadRecordView />
        )}
      </div>
    </div>
  );
}
