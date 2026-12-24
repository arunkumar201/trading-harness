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
  // Quiet, so the side stays the only strong colour of an order.
  plain:
    "rounded-md has-checked:bg-card has-checked:text-foreground has-checked:shadow-xs dark:has-checked:bg-foreground/15",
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
  // Sides are joined blocks of colour. The rest are tabs in a track.
  const toned = options.some((option) => option.tone);
  return (
    <fieldset className={cn("min-w-0", className)}>
      <legend className="sr-only">{legend}</legend>
      <div
        className={cn(
          "flex",
          toned ? "rounded-md border border-input" : "gap-0.5 rounded-lg bg-muted p-0.5",
        )}
      >
        {options.map((option) => (
          <label
            key={option.value}
            className={cn(
              "relative flex h-8 min-w-0 flex-1 cursor-pointer items-center justify-center px-1 font-medium text-muted-foreground transition-[color,background-color,scale] duration-100 select-none hover:text-foreground active:scale-[0.97] has-checked:font-semibold has-focus-visible:z-10 has-focus-visible:ring-[3px] has-focus-visible:ring-ring/50 has-disabled:cursor-not-allowed has-disabled:opacity-50 has-disabled:active:scale-100 motion-reduce:active:scale-100 compact:h-7",
              toned &&
                "border-l border-input first:rounded-l-sm first:border-l-0 last:rounded-r-sm not-has-checked:not-has-disabled:hover:bg-muted",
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
    <div className="flex flex-col gap-1.5">
      {/* One row: the name stands inside its box, and the number is the biggest thing in it. */}
      <div className="flex h-11 rounded-md border border-input bg-card focus-within:border-ring focus-within:ring-[3px] focus-within:ring-ring/35 has-aria-invalid:border-destructive compact:h-9">
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          className="h-full w-10 shrink-0 rounded-r-none border-r border-input"
          aria-label={`Lower ${label.toLowerCase()}`}
          onClick={() => onStep(-1)}
        >
          <MinusIcon />
        </Button>
        <div className="flex shrink-0 flex-col justify-center pl-2.5 leading-tight">
          <Label htmlFor={id} className="text-xs">
            {label}
          </Label>
          <span className="text-2xs text-muted-foreground">{unit}</span>
        </div>
        <Input
          ref={inputRef}
          id={id}
          value={value}
          inputMode={inputMode}
          autoComplete="off"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          className="h-full min-w-0 flex-1 rounded-none border-0 bg-transparent pr-3 text-right text-lg font-semibold tabular-nums shadow-none focus-visible:ring-0 aria-invalid:ring-0 md:text-lg dark:bg-transparent compact:text-base"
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
          variant="ghost"
          size="icon-sm"
          className="h-full w-10 shrink-0 rounded-l-none border-l border-input"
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
