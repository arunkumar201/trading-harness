import {
  CheckIcon,
  ChevronRightIcon,
  CircleAlertIcon,
  LoaderCircleIcon,
  SquareIcon,
} from "lucide-react";
import { Fragment, useEffect, useId, useState } from "react";

import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { DraftCard } from "./draft-card";
import type { ToolCallView } from "./store";
import { isDraftTool, resultDraft, stepText, toolTitle } from "./tool-info";

const MAX_RAW = 4000;
const ICONS = {
  running: LoaderCircleIcon,
  done: CheckIcon,
  failed: CircleAlertIcon,
  stopped: SquareIcon,
} as const;
const STATE_WORDS = {
  running: "Running",
  done: "Done",
  failed: "Failed",
  stopped: "Stopped",
} as const;

/** One step of an answer: what it did in a line, and on request what was asked and where it came from. */
export function ToolRow({
  tool,
  isSaidBelow,
}: {
  tool: ToolCallView;
  /** The answer under the steps holds the same words as the summary. */
  isSaidBelow: boolean;
}) {
  const [open, setOpen] = useState(false);
  const { result, state } = tool;
  const draft = resultDraft(tool);
  const Icon = ICONS[state];
  return (
    <li className="flex flex-col gap-1.5 py-0.5">
      <Collapsible open={open} onOpenChange={setOpen}>
        <CollapsibleTrigger asChild>
          <button
            type="button"
            className="group flex min-h-6 w-full min-w-0 items-center gap-2 rounded-xs text-left text-xs text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
          >
            <Icon
              aria-hidden
              className={cn(
                "size-3.5 shrink-0",
                state === "running" && "animate-spin text-primary",
                state === "done" && "text-up",
                state === "failed" && "text-destructive",
              )}
            />
            <span className="min-w-0 truncate">{stepText(tool)}</span>{" "}
            {state === "running" && <Elapsed />}
            <span
              className={cn(
                state === "done" ? "sr-only" : state === "failed" && "text-destructive",
              )}
            >
              {draft ? "Drafted" : STATE_WORDS[state]}
            </span>
            <ChevronRightIcon
              aria-hidden
              className={cn("size-3.5 shrink-0 transition-transform", open && "rotate-90")}
            />
          </button>
        </CollapsibleTrigger>
        {tool.error && <p className="pl-5.5 break-words text-destructive">{tool.error}</p>}
        {state === "stopped" && (
          <p className="pl-5.5 text-xs text-muted-foreground">
            You stopped waiting. It may still have finished.
          </p>
        )}
        <CollapsibleContent>
          <Details tool={tool} isSaidBelow={isSaidBelow} />
        </CollapsibleContent>
      </Collapsible>
      {draft && <DraftCard draft={draft} synthetic={result?.synthetic ?? false} />}
      {result && !draft && isDraftTool(tool.name) && (
        <p className="text-destructive">
          This draft can't be read here, so there is nothing to confirm. Use the Trade panel.
        </p>
      )}
    </li>
  );
}

/** How long a step has been running, once that is long enough to wonder about. */
function Elapsed() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setSeconds((now) => now + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  return seconds >= 2 ? <span className="shrink-0 tabular-nums">{seconds} s</span> : null;
}

const SOURCES: Record<string, string> = { "harness-monitoring": "Your alerts" };

function Details({ tool, isSaidBelow }: { tool: ToolCallView; isSaidBelow: boolean }) {
  const [showRaw, setShowRaw] = useState(false);
  const rawId = useId();
  const { result } = tool;
  const asked = Object.entries(tool.arguments).filter(
    ([, value]) => typeof value === "string" || typeof value === "number",
  );
  return (
    <div className="mt-1 ml-1.5 flex flex-col gap-1.5 border-l pl-3.5 text-xs">
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
        <dt className="text-muted-foreground">Tool</dt>
        <dd>{toolTitle(tool.name)}</dd>
        {asked.map(([name, value]) => (
          <Fragment key={name}>
            <dt className="text-muted-foreground">
              {name.charAt(0).toUpperCase() + name.slice(1).replaceAll("_", " ")}
            </dt>
            <dd className="break-words">{String(value).replaceAll("_", " ")}</dd>
          </Fragment>
        ))}
        {result && (
          <>
            <dt className="text-muted-foreground">Source</dt>
            <dd className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="break-words">
                {sourceLine(SOURCES[result.source] ?? result.source, result.as_of)}
              </span>
              {result.synthetic && <SampleBadge />}
            </dd>
          </>
        )}
      </dl>
      {result && !isSaidBelow && <p className="break-words">{result.summary}</p>}
      {result && (
        <Button
          size="xs"
          variant="ghost"
          className="-ml-1.5 self-start text-muted-foreground"
          aria-expanded={showRaw}
          aria-controls={showRaw ? rawId : undefined}
          onClick={() => setShowRaw(!showRaw)}
        >
          <ChevronRightIcon
            aria-hidden
            className={cn("transition-transform", showRaw && "rotate-90")}
          />
          Raw data
        </Button>
      )}
      {showRaw && (
        <pre
          id={rawId}
          // Scrolls, so the keyboard must be able to reach it.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          aria-label="Raw data"
          className="max-h-60 overflow-auto border bg-muted px-2 py-1.5 font-mono text-2xs"
        >
          {rawText(result?.data)}
        </pre>
      )}
    </div>
  );
}

function sourceLine(source: string, asOf: string | null): string {
  if (!asOf) return source;
  const when = /^\d{4}-\d{2}-\d{2}$/.test(asOf) ? formatDate(asOf) : formatDateTime(asOf);
  return `${source}, ${when}`;
}

function rawText(data: unknown): string {
  const text = JSON.stringify(data, null, 2) ?? "";
  if (text.length <= MAX_RAW) return text;
  return `${text.slice(0, MAX_RAW)}\n… cut here, ${text.length - MAX_RAW} more characters`;
}
