import { useState } from "react";

import type { ToolCallView } from "./store";
import { ToolGroup } from "./tool-group";
import { isDraftTool } from "./tool-info";
import { ToolRow } from "./tool-row";

const MANY = 4;

/** The steps of an answer. Many that all went well fold into one line, so the answer stays in view. */
export function ToolSteps({ tools, content }: { tools: ToolCallView[]; content: string }) {
  const [chosen, setChosen] = useState<boolean | null>(null);
  const list = (
    <ul aria-label="Steps" className="flex flex-col">
      {tools.map((tool) => (
        <ToolRow
          key={tool.call_id}
          tool={tool}
          // A command answers with the summary of its tool. Saying it twice only pushes the answer down.
          isSaidBelow={!!tool.result && content.includes(tool.result.summary)}
        />
      ))}
    </ul>
  );
  // An order that waits for a press is never inside something that can be closed.
  if (tools.length < MANY || tools.some((tool) => isDraftTool(tool.name))) return list;
  const allWell = tools.every((tool) => tool.state === "done");
  return (
    <ToolGroup label={`${tools.length} steps`} open={chosen ?? !allWell} onOpenChange={setChosen}>
      {list}
    </ToolGroup>
  );
}
