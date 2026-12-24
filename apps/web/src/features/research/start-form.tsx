import { useId, useState } from "react";

import { errorMessage } from "@/api/client";
import { useStartResearch } from "@/api/research-queries";
import { useServices } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { labelOf } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

/** The most that the backend takes. */
const MAX_QUESTION = 300;

/** Research on the stock that is selected in the workspace. */
export function StartForm({ onStarted }: { onStarted: (id: string) => void }) {
  const id = useId();
  const symbol = usePreferences((state) => state.symbol);
  const refusal = useRefusal("trader", "Starting research");
  const mode = useServices().data?.chat.mode;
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
          { symbol, question: question.trim() },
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
        {refusal ??
          (mode === "gemini"
            ? "Takes a minute or so. Each run uses the AI model, which costs money."
            : "Takes a few seconds. With no AI model connected it lists facts from prices, the market and news.")}
      </p>
    </form>
  );
}
