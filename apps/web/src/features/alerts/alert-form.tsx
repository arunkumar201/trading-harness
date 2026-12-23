import { useId, useState } from "react";

import type { Quote } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { labelOf } from "@/lib/instrument";
import { useFeed, useQuoteValue } from "@/live/hooks";

export interface AlertChoice<Id extends string> {
  id: Id;
  label: string;
  /** Otherwise the level is in percent. */
  isPrice: boolean;
}

interface Props<Id extends string> {
  symbol: string;
  choices: readonly [AlertChoice<Id>, ...AlertChoice<Id>[]];
  /** What the level box starts with. Empty while there is no price to start from. */
  startLevel: (id: Id, quote: Quote | undefined) => string;
  /** Adds the alert, or says why it can't. */
  onAdd: (id: Id, level: string, quote: Quote | undefined) => string | null;
  adding?: boolean;
  /** Why the last one was not added, when that came later. */
  failure?: string | null;
}

const selectHasPrice = (quote: Quote | undefined) => (quote ? 1 : 0);

/** Starts from the price when it opens, or from the first one to come. Later ticks don't change what is typed. */
export function AlertForm<Id extends string>(props: Props<Id>) {
  const { symbol, choices, startLevel, onAdd, adding = false, failure = null } = props;
  const { quotes } = useFeed();
  const [choice, setChoice] = useState(choices[0]);
  const [level, setLevel] = useState(() => startLevel(choices[0].id, quotes.get(symbol)));
  const [problem, setProblem] = useState<string | null>(null);
  const hasPrice = useQuoteValue(symbol, selectHasPrice);
  const [hadPrice, setHadPrice] = useState(hasPrice);
  if (hasPrice !== hadPrice) {
    setHadPrice(hasPrice);
    if (hasPrice && !level) setLevel(startLevel(choice.id, quotes.get(symbol)));
  }
  const id = useId();
  const error = problem ?? failure;

  return (
    <form
      aria-label="New alert"
      noValidate
      className="flex flex-col gap-1.5 border-b px-2.5 py-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!adding) setProblem(onAdd(choice.id, level, quotes.get(symbol)));
      }}
    >
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex min-w-40 flex-1 flex-col gap-1.5 @lg:max-w-60">
          <Label htmlFor={`${id}-condition`}>When {labelOf(symbol)}</Label>
          <select
            id={`${id}-condition`}
            value={choice.id}
            className="h-8 rounded-md border border-input bg-card px-2 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50"
            onChange={(event) => {
              const next = choices.find((item) => item.id === event.target.value) ?? choice;
              if (next.isPrice !== choice.isPrice) {
                setLevel(startLevel(next.id, quotes.get(symbol)));
              }
              setChoice(next);
              setProblem(null);
            }}
          >
            {choices.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex w-28 flex-col gap-1.5">
          <Label htmlFor={`${id}-level`}>{choice.isPrice ? "Price, ₹" : "Change, %"}</Label>
          <Input
            id={`${id}-level`}
            value={level}
            inputMode={choice.isPrice ? "decimal" : "text"}
            autoComplete="off"
            className="h-8 text-right shadow-none"
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${id}-error` : undefined}
            onFocus={(event) => event.target.select()}
            onChange={(event) => {
              setLevel(event.target.value);
              setProblem(null);
            }}
          />
        </div>
        <Button type="submit" size="sm" disabled={adding}>
          Add alert
        </Button>
      </div>
      {error && (
        <p id={`${id}-error`} role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </form>
  );
}
