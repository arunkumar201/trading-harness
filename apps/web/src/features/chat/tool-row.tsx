import { ChevronRightIcon } from "lucide-react";
import { useId, useState } from "react";

import { useInstruments } from "@/api/queries";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { DraftCard } from "./draft-card";
import type { ToolCallView } from "./store";
import {
  isDraftTool,
  isInAiView,
  resultBacktestId,
  resultDraft,
  resultResearchId,
  resultSymbol,
  toolTitle,
} from "./tool-info";

const MAX_RAW = 4000;
const STATE_WORDS = {
  running: "Running",
  done: "Done",
  failed: "Failed",
  stopped: "Stopped",
} as const;

export function ToolRow({
  tool,
  isSaidBelow,
}: {
  tool: ToolCallView;
  /** The answer under the tools holds the same words as the summary. */
  isSaidBelow: boolean;
}) {
  const { result } = tool;
  const draft = resultDraft(tool);
  const input = Object.values(tool.arguments)
    .filter((value) => typeof value === "string" || typeof value === "number")
    .join(" ");
  return (
    <li className="flex flex-col gap-1 border-b px-2 py-1.5 last:border-b-0">
      <div className="flex min-w-0 items-baseline gap-2 text-xs">
        <span className="shrink-0 font-medium">{toolTitle(tool.name)}</span>
        <span className="min-w-0 flex-1 truncate text-muted-foreground">{input}</span>
        <span
          className={cn(
            "shrink-0",
            tool.state === "failed" ? "text-destructive" : "text-muted-foreground",
            tool.state === "running" && "animate-pulse",
          )}
        >
          {draft ? "Drafted" : STATE_WORDS[tool.state]}
        </span>
      </div>
      {result && !isSaidBelow && <p className="break-words">{result.summary}</p>}
      {draft && <DraftCard draft={draft} synthetic={result?.synthetic ?? false} />}
      {result && !draft && isDraftTool(tool.name) && (
        <p className="text-destructive">
          This draft can't be read here, so there is nothing to confirm. Use the Trade panel.
        </p>
      )}
      {tool.error && <p className="break-words text-destructive">{tool.error}</p>}
      {tool.state === "stopped" && (
        <p className="text-muted-foreground">You stopped waiting. It may still have finished.</p>
      )}
      {result && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <span className="break-words">{sourceLine(result.source, result.as_of)}</span>
          {result.synthetic && <SampleBadge />}
        </div>
      )}
      {result && <ToolActions tool={tool} />}
    </li>
  );
}

function sourceLine(source: string, asOf: string | null): string {
  if (!asOf) return source;
  const when = /^\d{4}-\d{2}-\d{2}$/.test(asOf) ? formatDate(asOf) : formatDateTime(asOf);
  return `${source}, ${when}`;
}

function ToolActions({ tool }: { tool: ToolCallView }) {
  const [open, setOpen] = useState(false);
  const rawId = useId();
  const setSymbol = usePreferences((state) => state.setSymbol);
  const openBacktest = useIntents((state) => state.openBacktest);
  const openResearch = useIntents((state) => state.openResearch);
  const openPanel = useIntents((state) => state.openPanel);
  const instruments = useInstruments().data?.instruments;
  const named = resultSymbol(tool);
  // A chart of a symbol the backend doesn't know would only show an error.
  const known = !instruments || instruments.some(({ symbol }) => symbol === named);
  const symbol = known ? named : null;
  const backtestId = resultBacktestId(tool);
  const researchId = resultResearchId(tool);
  return (
    <>
      <div className="flex flex-wrap items-center gap-1">
        {symbol && (
          <Button size="xs" variant="outline" onClick={() => setSymbol(symbol)}>
            Open chart <span className="sr-only">of {symbol}</span>
          </Button>
        )}
        {symbol && isInAiView(tool.name) && (
          <Button
            size="xs"
            variant="outline"
            onClick={() => {
              setSymbol(symbol);
              openPanel("predictions");
            }}
          >
            Open AI view <span className="sr-only">of {symbol}</span>
          </Button>
        )}
        {backtestId && (
          <Button size="xs" variant="outline" onClick={() => openBacktest(backtestId)}>
            Open backtest
          </Button>
        )}
        {researchId && (
          <Button size="xs" variant="outline" onClick={() => openResearch(researchId)}>
            Open research
          </Button>
        )}
        <Button
          size="xs"
          variant="ghost"
          className="text-muted-foreground"
          aria-expanded={open}
          aria-controls={open ? rawId : undefined}
          onClick={() => setOpen(!open)}
        >
          <ChevronRightIcon
            aria-hidden
            className={cn("transition-transform", open && "rotate-90")}
          />
          Raw data
        </Button>
      </div>
      {open && (
        <pre
          id={rawId}
          // Scrolls, so the keyboard must be able to reach it.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          aria-label="Raw data"
          className="max-h-60 overflow-auto border bg-muted px-2 py-1.5 font-mono text-2xs"
        >
          {rawText(tool.result?.data)}
        </pre>
      )}
    </>
  );
}

function rawText(data: unknown): string {
  const text = JSON.stringify(data, null, 2) ?? "";
  if (text.length <= MAX_RAW) return text;
  return `${text.slice(0, MAX_RAW)}\n… cut here, ${text.length - MAX_RAW} more characters`;
}
