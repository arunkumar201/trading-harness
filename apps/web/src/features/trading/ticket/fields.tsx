import { MinusIcon, PlusIcon } from "lucide-react";
import { useId, type ReactNode, type Ref } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

interface Choice<T extends string> {
  value: T;
  label: string;
  disabled?: boolean;
  /** The colour of the chosen one. A side has its own, so a sell can't pass for a buy. */
  tone?: "up" | "down";
}

const CHOSEN = {
  up: "has-checked:bg-up has-checked:text-white dark:has-checked:text-neutral-950",
  down: "has-checked:bg-down has-checked:text-white dark:has-checked:text-neutral-950",
  plain: "has-checked:bg-primary has-checked:text-primary-foreground",
} as const;

/** One choice out of a few. Real radio inputs, so arrow keys and screen readers work by themselves. */
export function SegmentedControl<T extends string>({
  legend,
  value,
  options,
  onChange,
  className,
}: {
  legend: string;
  value: T;
  options: readonly Choice<T>[];
  onChange: (value: T) => void;
  className?: string;
}) {
  const name = useId();
  return (
    <fieldset className={cn("min-w-0", className)}>
      <legend className="sr-only">{legend}</legend>
      <div className="flex rounded-md border border-input">
        {options.map((option) => (
          <label
            key={option.value}
            className={cn(
              "relative flex h-8 min-w-0 flex-1 cursor-pointer items-center justify-center border-l border-input px-1 font-medium text-muted-foreground transition-[color,background-color,scale] duration-100 select-none first:rounded-l-sm first:border-l-0 last:rounded-r-sm hover:text-foreground not-has-checked:not-has-disabled:hover:bg-muted active:scale-[0.97] has-checked:font-semibold has-focus-visible:z-10 has-focus-visible:ring-[3px] has-focus-visible:ring-ring/50 has-disabled:cursor-not-allowed has-disabled:opacity-50 has-disabled:active:scale-100 motion-reduce:active:scale-100 compact:h-7",
              CHOSEN[option.tone ?? "plain"],
            )}
          >
            <input
              type="radio"
              className="absolute inset-0 cursor-[inherit] opacity-0"
              name={name}
              value={option.value}
              checked={value === option.value}
              disabled={option.disabled}
              onChange={() => onChange(option.value)}
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

interface NumberFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** Adds one step up or down. The arrow keys and the buttons use it. */
  onStep: (direction: 1 | -1) => void;
  error: string | undefined;
  inputMode: "numeric" | "decimal";
  unit: string;
  inputRef?: Ref<HTMLInputElement>;
  children?: ReactNode;
}

/** A text input, because type="number" changes value on scroll and hides what it can't read. */
export function NumberField({
  label,
  value,
  onChange,
  onStep,
  error,
  inputMode,
  unit,
  inputRef,
  children,
}: NumberFieldProps) {
  const id = useId();
  const errorId = `${id}-error`;
  return (
    // The name stands beside its box, so that the whole form fits above the review button.
    <div className="grid grid-cols-[6.5rem_minmax(0,1fr)] items-center gap-x-2 gap-y-1.5 *:col-start-2">
      <div className="col-start-1! flex flex-col">
        <Label htmlFor={id}>{label}</Label>
        <span className="text-2xs text-muted-foreground">{unit}</span>
      </div>
      <div className="flex">
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          className="rounded-r-none border-input shadow-none"
          aria-label={`Lower ${label.toLowerCase()}`}
          onClick={() => onStep(-1)}
        >
          <MinusIcon />
        </Button>
        <Input
          ref={inputRef}
          id={id}
          value={value}
          inputMode={inputMode}
          autoComplete="off"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          className="h-8 rounded-none border-x-0 text-right shadow-none focus-visible:z-10"
          onChange={(event) => onChange(event.target.value)}
          onFocus={(event) => event.target.select()}
          onKeyDown={(event) => {
            if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
            event.preventDefault();
            onStep(event.key === "ArrowUp" ? 1 : -1);
          }}
        />
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          className="rounded-l-none border-input shadow-none"
          aria-label={`Raise ${label.toLowerCase()}`}
          onClick={() => onStep(1)}
        >
          <PlusIcon />
        </Button>
      </div>
      {error && (
        <p id={errorId} role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
      {children}
    </div>
  );
}
