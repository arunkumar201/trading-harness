import { useId, useState } from "react";

import type { Quote } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useFeed, useQuoteValue } from "@/live/hooks";

import { useAlerts } from "./alert-store";
import {
  CONDITION_LABEL,
  CONDITIONS,
  isPriceCondition,
  measure,
  parseLevel,
  whyNotNow,
  type Condition,
} from "./conditions";

const selectHasPrice = (quote: Quote | undefined) => (quote ? 1 : 0);

/** Starts from the price when it opens, or from the first one to come. Later ticks don't change what is typed. */
export function CreateAlertForm({ symbol }: { symbol: string }) {
  const { quotes } = useFeed();
  const add = useAlerts((state) => state.add);
  const startLevel = (condition: Condition) =>
    measure(condition, quotes.get(symbol))?.toFixed(2) ?? "";
  const [condition, setCondition] = useState<Condition>("price_above");
  const [level, setLevel] = useState(() => startLevel("price_above"));
  const [error, setError] = useState<string | null>(null);
  const hasPrice = useQuoteValue(symbol, selectHasPrice);
  const [hadPrice, setHadPrice] = useState(hasPrice);
  if (hasPrice !== hadPrice) {
    setHadPrice(hasPrice);
    if (hasPrice && !level) setLevel(startLevel(condition));
  }
  const id = useId();
  const isPrice = isPriceCondition(condition);

  const submit = () => {
    const value = parseLevel(condition, level);
    if (value === null) {
      setError(isPrice ? "Enter a price above 0." : "Enter a percentage, for example 2 or -1.5.");
      return;
    }
    const rule = { symbol, condition, level: value };
    const problem = whyNotNow(rule, quotes.get(symbol));
    setError(problem);
    if (!problem) add(rule);
  };

  return (
    <form
      aria-label="New alert"
      noValidate
      className="flex flex-col gap-1.5 border-b px-2.5 py-2"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex min-w-40 flex-1 flex-col gap-1.5 @lg:max-w-60">
          <Label htmlFor={`${id}-condition`}>When {symbol}</Label>
          <select
            id={`${id}-condition`}
            value={condition}
            className="h-8 rounded-md border border-input bg-card px-2 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50"
            onChange={(event) => {
              const next = event.target.value as Condition;
              if (isPriceCondition(next) !== isPrice) setLevel(startLevel(next));
              setCondition(next);
              setError(null);
            }}
          >
            {CONDITIONS.map((name) => (
              <option key={name} value={name}>
                {CONDITION_LABEL[name]}
              </option>
            ))}
          </select>
        </div>
        <div className="flex w-28 flex-col gap-1.5">
          <Label htmlFor={`${id}-level`}>{isPrice ? "Price, ₹" : "Change, %"}</Label>
          <Input
            id={`${id}-level`}
            value={level}
            inputMode={isPrice ? "decimal" : "text"}
            autoComplete="off"
            className="h-8 text-right shadow-none"
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${id}-error` : undefined}
            onFocus={(event) => event.target.select()}
            onChange={(event) => {
              setLevel(event.target.value);
              setError(null);
            }}
          />
        </div>
        <Button type="submit" size="sm">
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
