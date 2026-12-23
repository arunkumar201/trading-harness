import { useId, useRef, useState, type FormEvent } from "react";

import { errorMessage } from "@/api/client";
import { useBacktestRules } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { BacktestSpec } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import {
  formValues,
  toSpec,
  todayInIndia,
  useChanges,
  USUAL_RULES,
  validate,
  type Field,
} from "./form-state";
import { COSTS_INFO, STRATEGY_INFO } from "./strategies";

const FIELDS: { field: Field; label: string; date?: boolean }[] = [
  { field: "lookback", label: "Lookback, sessions" },
  { field: "top_n", label: "Stocks to hold" },
  { field: "rebalance_days", label: "Rebalance, sessions" },
  { field: "slippage_bps", label: "Slippage, bps" },
  { field: "initial_capital", label: "Starting capital, ₹" },
  { field: "start", label: "From (optional)", date: true },
  { field: "end", label: "To (optional)", date: true },
];

interface BacktestFormProps {
  running: boolean;
  error: unknown;
  onRun: (spec: BacktestSpec) => void;
}

export function BacktestForm({ running, error, onRun }: BacktestFormProps) {
  const id = useId();
  const form = useRef<HTMLFormElement>(null);
  const rules = useBacktestRules().data ?? USUAL_RULES;
  const values = formValues(useChanges(), rules);
  const [left, setLeft] = useState<ReadonlySet<Field>>(new Set());
  const today = todayInIndia();
  const refusal = useRefusal("trader", "Running a backtest");
  const errors = validate(values, today, rules);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (running || refusal) return;
    const wrong = FIELDS.find(({ field }) => errors[field]);
    if (!wrong) return onRun(toSpec(values));
    setLeft(new Set(FIELDS.map(({ field }) => field)));
    form.current?.querySelector<HTMLInputElement>(`[name="${wrong.field}"]`)?.focus();
  };

  return (
    <form ref={form} noValidate onSubmit={submit} aria-label="New backtest">
      <div className="grid grid-cols-2 items-end gap-x-2 gap-y-2 p-3">
        <Choice
          id={`${id}-strategy`}
          label="Strategy"
          value={values.strategy}
          options={rules.strategies.map((name) => [name, STRATEGY_INFO[name].title])}
          onPick={(strategy) => useChanges.setState({ strategy })}
          help={STRATEGY_INFO[values.strategy].plain}
        />
        {FIELDS.map(({ field, label, date }) => {
          const message = left.has(field) ? errors[field] : undefined;
          return (
            <div
              key={field}
              className={
                field === "initial_capital"
                  ? "col-span-2 flex flex-col gap-1"
                  : "flex flex-col gap-1 self-start"
              }
            >
              <label htmlFor={`${id}-${field}`} className="text-xs text-muted-foreground">
                {label}
              </label>
              <Input
                id={`${id}-${field}`}
                name={field}
                type={date ? "date" : "text"}
                inputMode={date ? undefined : "decimal"}
                autoComplete="off"
                max={date ? today : undefined}
                value={values[field]}
                aria-invalid={message ? true : undefined}
                aria-describedby={message ? `${id}-${field}-error` : undefined}
                onChange={(event) => useChanges.setState({ [field]: event.target.value })}
                onBlur={() => setLeft((before) => new Set(before).add(field))}
                className={date ? "h-8 px-1.5 md:text-xs" : "h-8 px-2"}
              />
              {message && (
                <p id={`${id}-${field}-error`} className="text-xs text-destructive">
                  {message}
                </p>
              )}
            </div>
          );
        })}
        <Choice
          id={`${id}-costs`}
          label="Charges"
          value={values.costs}
          options={rules.costs.map((name) => [name, COSTS_INFO[name].title])}
          onPick={(costs) => useChanges.setState({ costs })}
          help={COSTS_INFO[values.costs].plain}
        />
      </div>
      <div className="sticky bottom-0 flex flex-col gap-1.5 border-t bg-card px-3 py-2">
        {error !== null && !running && (
          <p role="alert" className="text-destructive">
            {errorMessage(error)}
          </p>
        )}
        {refusal && <p className="text-xs text-muted-foreground">{refusal}</p>}
        <Button type="submit" size="sm" disabled={running || refusal !== null} className="w-full">
          {running ? "Running…" : "Run backtest"}
        </Button>
      </div>
    </form>
  );
}

interface ChoiceProps<T extends string> {
  id: string;
  label: string;
  value: T;
  options: [T, string][];
  onPick: (value: T) => void;
  help: string;
}

function Choice<T extends string>({ id, label, value, options, onPick, help }: ChoiceProps<T>) {
  return (
    <div className="col-span-2 flex flex-col gap-1">
      <label htmlFor={id} className="text-xs text-muted-foreground">
        {label}
      </label>
      <Select value={value} onValueChange={(picked) => onPick(picked as T)}>
        <SelectTrigger id={id} size="sm" aria-describedby={`${id}-plain`} className="w-full px-2">
          <SelectValue />
        </SelectTrigger>
        <SelectContent position="popper">
          {options.map(([name, title]) => (
            <SelectItem key={name} value={name}>
              {title}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <p id={`${id}-plain`} className="text-xs text-muted-foreground">
        {help}
      </p>
    </div>
  );
}
