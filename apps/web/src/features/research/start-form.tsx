import { useId, useState } from "react";

import { errorMessage } from "@/api/client";
import { useResearchOptions, useStartResearch } from "@/api/research-queries";
import { useRefusal } from "@/api/roles";
import { type DepthOption, RESEARCH_DEPTHS, type ResearchDepth } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { isIndian, labelOf } from "@/lib/instrument";
import { OpenIntegration, useIntegration } from "@/features/integrations";
import { formatUsd } from "@/lib/usd";
import { usePreferences } from "@/workspace/preferences";

/** The most that the backend takes. */
const MAX_QUESTION = 300;

/** Research on the stock that is selected in the workspace. */
export function StartForm({ onStarted }: { onStarted: (id: string) => void }) {
  const id = useId();
  const symbol = usePreferences((state) => state.symbol);
  const role = useRefusal("trader", "Starting research");
  const { data: options } = useResearchOptions();
  const [asked, setAsked] = useState<ResearchDepth>("standard");
  const optionOf = (depth: ResearchDepth) => options?.depths.find((item) => item.depth === depth);
  // The committee may be switched off while it is chosen.
  const depth = optionOf(asked)?.open === false ? "standard" : asked;
  const chosen = optionOf(depth);
  const isOff = optionOf("standard")?.open === false;
  const abroad = isIndian(symbol) ? null : "Research is for Indian shares only. Choose one first.";
  const refusal = role ?? abroad ?? (isOff ? (chosen?.reason ?? null) : null);
  const [question, setQuestion] = useState("");
  const { mutate, isPending, error } = useStartResearch();
  return (
    <form
      aria-label="Start research"
      className="flex flex-col gap-1.5 border-b px-3 py-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (isPending || refusal) return;
        mutate(
          { symbol, question: question.trim(), depth },
          {
            onSuccess: ({ data }) => {
              setQuestion("");
              onStarted(data.run_id);
            },
          },
        );
      }}
    >
      <label htmlFor={`${id}-question`} className="text-xs text-muted-foreground">
        Question about {labelOf(symbol)}, if you have one
      </label>
      <Input
        id={`${id}-question`}
        autoComplete="off"
        maxLength={MAX_QUESTION}
        value={question}
        disabled={refusal !== null}
        onChange={(event) => setQuestion(event.target.value)}
        className="h-8 px-2"
      />
      {options && !isOff && (
        <fieldset disabled={refusal !== null} className="flex flex-col gap-1">
          <legend className="sr-only">Kind of research</legend>
          {RESEARCH_DEPTHS.map((item) => (
            <DepthChoice
              key={item}
              option={optionOf(item)}
              depth={item}
              isChosen={item === depth}
              onChoose={() => setAsked(item)}
            />
          ))}
        </fieldset>
      )}
      {error && !isPending && (
        <p role="alert" className="text-destructive">
          {errorMessage(error)}
        </p>
      )}
      <Button
        type="submit"
        size="sm"
        disabled={isPending || refusal !== null}
        aria-describedby={`${id}-help`}
      >
        {isPending ? "Starting…" : `Research ${labelOf(symbol)}`}
      </Button>
      <p id={`${id}-help`} className="text-xs text-muted-foreground">
        {refusal ?? costOf(chosen)}
      </p>
      {isOff && <OpenIntegration id="ai_research">Turn on AI research</OpenIntegration>}
    </form>
  );
}

const costOf = (option: DepthOption | undefined): string => {
  if (!option) return "Takes a minute or so. With an AI model connected, each run costs money.";
  if (!option.max_cost_usd)
    return "Takes a few seconds. With no AI model connected it lists facts from prices, the market and news.";
  return `Takes a minute or more and costs ${formatUsd(option.max_cost_usd)} at most.`;
};

const KINDS: Record<ResearchDepth, { title: string; about: string }> = {
  standard: { title: "Standard", about: "Seven researchers and a reviewer" },
  committee: { title: "Committee", about: "Also a bull and bear debate and a risk review" },
};

interface DepthChoiceProps {
  depth: ResearchDepth;
  option: DepthOption | undefined;
  isChosen: boolean;
  onChoose: () => void;
}

function DepthChoice({ depth, option, isChosen, onChoose }: DepthChoiceProps) {
  const id = useId();
  const { title, about } = KINDS[depth];
  const { summary } = useIntegration("research_committee");
  if (!option) return null;
  return (
    <div className="flex items-baseline gap-2">
      <input
        id={id}
        type="radio"
        name="research-depth"
        checked={isChosen}
        disabled={!option.open}
        aria-describedby={`${id}-about`}
        onChange={onChoose}
        className="translate-y-0.5 accent-primary"
      />
      <div className="min-w-0">
        <label htmlFor={id}>{title}</label>
        <p id={`${id}-about`} className="text-xs text-muted-foreground">
          {option.open ? about : option.reason}
        </p>
        {!option.open && depth === "committee" && (
          <OpenIntegration id="research_committee">
            {summary?.state === "off" ? "Turn it on" : "See what is missing"}
          </OpenIntegration>
        )}
      </div>
    </div>
  );
}
