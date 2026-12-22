import { useId, useRef, useState, type FormEvent } from "react";

import { errorMessage } from "@/api/client";
import { STRATEGIES, type BacktestSpec } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import { toSpec, todayInIndia, useFormValues, validate, type Field } from "./form-state";
import { STRATEGY_INFO } from "./strategies";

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
  const values = useFormValues();
  const [left, setLeft] = useState<ReadonlySet<Field>>(new Set());
  const today = todayInIndia();
  const errors = validate(values, today);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (running) return;
    const wrong = FIELDS.find(({ field }) => errors[field]);
    if (!wrong) return onRun(toSpec(values));
    setLeft(new Set(FIELDS.map(({ field }) => field)));
    form.current?.querySelector<HTMLInputElement>(`[name="${wrong.field}"]`)?.focus();
  };

  return (
    <form ref={form} noValidate onSubmit={submit} aria-label="New backtest">
      <div className="grid grid-cols-2 items-end gap-x-2 gap-y-2 p-3">
        <div className="col-span-2 flex flex-col gap-1">
          <label htmlFor={`${id}-strategy`} className="text-xs text-muted-foreground">
            Strategy
          </label>
          <Select
            value={values.strategy}
            onValueChange={(value) => {
              const strategy = STRATEGIES.find((item) => item === value);
              if (strategy) useFormValues.setState({ strategy });
            }}
          >
            <SelectTrigger
              id={`${id}-strategy`}
              size="sm"
              aria-describedby={`${id}-plain`}
              className="w-full px-2"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper">
              {STRATEGIES.map((strategy) => (
                <SelectItem key={strategy} value={strategy}>
                  {STRATEGY_INFO[strategy].title}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p id={`${id}-plain`} className="text-xs text-muted-foreground">
            {STRATEGY_INFO[values.strategy].plain}
          </p>
        </div>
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
                onChange={(event) => useFormValues.setState({ [field]: event.target.value })}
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
        <p className="col-span-2 text-xs text-muted-foreground">
          Brokerage, taxes and fees use Zerodha delivery rates.
        </p>
      </div>
      <div className="sticky bottom-0 flex flex-col gap-1.5 border-t bg-card px-3 py-2">
        {error !== null && !running && (
          <p role="alert" className="text-destructive">
            {errorMessage(error)}
          </p>
        )}
        <Button type="submit" size="sm" disabled={running} className="w-full">
          {running ? "Running…" : "Run backtest"}
        </Button>
      </div>
    </form>
  );
}
