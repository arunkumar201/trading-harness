import { useId, useState } from "react";

import type { AlertInterval } from "@/api/http/tool-shapes";
import type { Quote } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { isIndian, labelOf } from "@/lib/instrument";
import { useFeed, useQuoteValue } from "@/live/hooks";

export interface AlertChoice<Id extends string> {
  id: Id;
  label: string;
  /** Choices with the same group stand together under its name. */
  group?: string;
  /** What the number is, as the label of its box. Null for a condition without one. */
  level: string | null;
  /** How many bars the condition looks back over, to start with. Left out where nobody may choose. */
  period?: string;
  /** The bars it can look at, the usual one first. Left out for a condition on the price itself. */
  intervals?: readonly [AlertInterval, ...AlertInterval[]];
  /** When it is judged, in a sentence. */
  help?: string;
}

/** What the person typed. */
export interface AlertInput {
  level: string;
  period: string;
  interval: AlertInterval;
}

/** Why the alert can't be added, and the box to put right. */
export interface AlertProblem {
  field: "level" | "period";
  message: string;
}

/** The label of a box that holds a price in rupees. */
export const PRICE = "Price, ₹";
export const PERCENT = "Change, %";

const INTERVAL_WORDS: Record<AlertInterval, string> = {
  "1m": "1 minute",
  "5m": "5 minutes",
  "15m": "15 minutes",
  "1h": "1 hour",
  "1d": "1 day",
};

interface Props<Id extends string> {
  symbol: string;
  choices: readonly [AlertChoice<Id>, ...AlertChoice<Id>[]];
  /** What the level box starts with. Empty while there is no price to start from. */
  startLevel: (id: Id, quote: Quote | undefined) => string;
  /** Adds the alert, or says why it can't. */
  onAdd: (id: Id, input: AlertInput, quote: Quote | undefined) => AlertProblem | null;
  /** What to start with instead, when someone asked for this alert elsewhere. */
  seed?: { choice: Id; level: number } | null;
  adding?: boolean;
  /** Why the last one was not added, when that came later. */
  failure?: string | null;
  /** Why this person may not add one. */
  refusal?: string | null;
}

const selectHasPrice = (quote: Quote | undefined) => (quote ? 1 : 0);

/** A US share has no live price to watch, only the last close. */
export function AlertForm<Id extends string>(props: Props<Id>) {
  if (isIndian(props.symbol)) return <Form {...props} />;
  return (
    <p role="note" className="border-b px-2.5 py-2 text-xs text-muted-foreground">
      There are no alerts on {labelOf(props.symbol)}, because US shares have no live prices here.
      Choose an Indian share to add one.
    </p>
  );
}

/** Starts from the price when it opens, or from the first one to come. Later ticks don't change what is typed. */
function Form<Id extends string>(props: Props<Id>) {
  const { symbol, choices, startLevel, onAdd, seed = null, adding = false, failure = null } = props;
  const { refusal = null } = props;
  const { quotes } = useFeed();
  const [choice, setChoice] = useState(
    () => choices.find(({ id }) => id === seed?.choice) ?? choices[0],
  );
  const [level, setLevel] = useState(() =>
    seed ? seed.level.toFixed(2) : startLevel(choice.id, quotes.get(symbol)),
  );
  const [period, setPeriod] = useState(choice.period ?? "");
  const [picked, setPicked] = useState<AlertInterval | null>(null);
  const [problem, setProblem] = useState<AlertProblem | null>(null);
  const usual = choice.intervals?.[0] ?? "5m";
  const interval = picked && choice.intervals?.includes(picked) ? picked : usual;
  const hasPrice = useQuoteValue(symbol, selectHasPrice);
  const [hadPrice, setHadPrice] = useState(hasPrice);
  if (hasPrice !== hadPrice) {
    setHadPrice(hasPrice);
    if (hasPrice && !level) setLevel(startLevel(choice.id, quotes.get(symbol)));
  }
  const id = useId();
  const error = problem?.message ?? failure;
  const invalid = (field: AlertProblem["field"]) =>
    problem?.field === field
      ? ({ "aria-invalid": true, "aria-describedby": `${id}-error` } as const)
      : {};
  const groups = [...new Set(choices.map(({ group }) => group))];

  return (
    <form
      aria-label="New alert"
      noValidate
      className="flex flex-col gap-1.5 border-b px-2.5 py-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!adding && !refusal) {
          setProblem(onAdd(choice.id, { level, period, interval }, quotes.get(symbol)));
        }
      }}
    >
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex min-w-40 flex-1 flex-col gap-1.5 @lg:max-w-60">
          <Label htmlFor={`${id}-condition`}>When {labelOf(symbol)}</Label>
          <Select
            value={choice.id}
            onValueChange={(pickedId) => {
              const next = choices.find((item) => item.id === pickedId) ?? choice;
              const quote = quotes.get(symbol);
              const start = startLevel(next.id, quote);
              // The same kind of number keeps what was typed.
              if (next.level !== choice.level || start !== startLevel(choice.id, quote)) {
                setLevel(start);
              }
              setPeriod(next.period ?? "");
              setChoice(next);
              setProblem(null);
            }}
          >
            <SelectTrigger id={`${id}-condition`} size="sm" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper">
              {groups.map((group) => {
                const options = choices
                  .filter((item) => item.group === group)
                  .map((item) => (
                    <SelectItem key={item.id} value={item.id}>
                      {item.label}
                    </SelectItem>
                  ));
                if (!group) return options;
                return (
                  <SelectGroup key={group}>
                    <SelectLabel>{group}</SelectLabel>
                    {options}
                  </SelectGroup>
                );
              })}
            </SelectContent>
          </Select>
        </div>
        {choice.period !== undefined && (
          <div className="flex w-16 flex-col gap-1.5">
            <Label htmlFor={`${id}-period`}>Bars</Label>
            <Input
              id={`${id}-period`}
              value={period}
              inputMode="numeric"
              autoComplete="off"
              className="h-8 text-right shadow-none"
              {...invalid("period")}
              onFocus={(event) => event.target.select()}
              onChange={(event) => {
                setPeriod(event.target.value);
                setProblem(null);
              }}
            />
          </div>
        )}
        {choice.level !== null && (
          <div className="flex w-28 flex-col gap-1.5">
            <Label htmlFor={`${id}-level`}>{choice.level}</Label>
            <Input
              id={`${id}-level`}
              value={level}
              inputMode={choice.level === PRICE ? "decimal" : "text"}
              autoComplete="off"
              className="h-8 text-right shadow-none"
              {...invalid("level")}
              onFocus={(event) => event.target.select()}
              onChange={(event) => {
                setLevel(event.target.value);
                setProblem(null);
              }}
            />
          </div>
        )}
        {choice.intervals && (
          <div className="flex w-28 flex-col gap-1.5">
            <Label htmlFor={`${id}-interval`}>Length of a bar</Label>
            <Select
              value={interval}
              onValueChange={(picked) =>
                setPicked(choice.intervals?.find((item) => item === picked) ?? null)
              }
            >
              <SelectTrigger id={`${id}-interval`} size="sm" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent position="popper">
                {choice.intervals.map((item) => (
                  <SelectItem key={item} value={item}>
                    {INTERVAL_WORDS[item]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}
        <Button
          type="submit"
          size="sm"
          disabled={adding || refusal !== null}
          aria-describedby={refusal ? `${id}-refusal` : undefined}
        >
          Add alert
        </Button>
      </div>
      {refusal && (
        <p id={`${id}-refusal`} className="text-xs text-muted-foreground">
          {refusal}
        </p>
      )}
      {choice.help && <p className="text-xs text-muted-foreground">{choice.help}</p>}
      {error && (
        <p id={`${id}-error`} role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </form>
  );
}
