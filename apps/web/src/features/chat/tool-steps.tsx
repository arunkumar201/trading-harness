/** Grouping of steps, after Zelvara's tool group. See apps/web/src/vendor/zelvara. */
import { ChevronRightIcon } from "lucide-react";
import { useState } from "react";

import { cn } from "@/lib/utils";

import type { ToolCallView } from "./store";
import { isDraftTool } from "./tool-info";
import { ToolRow } from "./tool-row";

const MANY = 4;

/** The steps of an answer. Many that all went well fold into one line, so the answer stays in view. */
export function ToolSteps({ tools, content }: { tools: ToolCallView[]; content: string }) {
  const [open, setOpen] = useState(false);
  // A failed step, and an order that waits for a press, are never folded away.
  const folds =
    tools.length >= MANY && tools.every((tool) => tool.state === "done" && !isDraftTool(tool.name));
  return (
    <div className="flex flex-col">
      {folds && (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="flex min-h-6 items-center gap-2 self-start rounded-xs text-xs text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
        >
          <ChevronRightIcon
            aria-hidden
            className={cn("size-3.5 transition-transform", open && "rotate-90")}
          />
          {tools.length} steps
        </button>
      )}
      {(!folds || open) && (
        <ul aria-label="Steps" className={cn("flex flex-col", folds && "ml-1.5 border-l pl-3")}>
          {tools.map((tool) => (
            <ToolRow
              key={tool.call_id}
              tool={tool}
              // A command answers with the summary of its tool. Saying it twice only pushes the answer down.
              isSaidBelow={!!tool.result && content.includes(tool.result.summary)}
            />
          ))}
        </ul>
      )}
    </div>
  );
}
