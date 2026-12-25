import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** The three columns of a preview: what to pick, what happens and what waits for a yes. */
export function DemoFrame({
  list,
  children,
  ask,
}: {
  list: ReactNode;
  children: ReactNode;
  ask: ReactNode;
}) {
  return (
    <div className="grid grid-cols-1 lg:min-h-[26rem] lg:grid-cols-[15rem_minmax(0,1fr)_18rem]">
      <div className="border-b border-border p-4 lg:border-r lg:border-b-0">{list}</div>
      <div className="grid min-w-0 content-start gap-5 p-4 sm:p-6">{children}</div>
      <div className="border-t border-border p-4 lg:border-t-0 lg:border-l">{ask}</div>
    </div>
  );
}

export function Picker<Key extends string>({
  label,
  options,
  value,
  onPick,
}: {
  label: string;
  options: readonly { key: Key; title: string; note: string }[];
  value: Key;
  onPick: (key: Key) => void;
}) {
  return (
    <div className="grid content-start gap-3">
      <p className="text-sm font-semibold">{label}</p>
      <ul className="grid grid-cols-2 gap-2 lg:grid-cols-1">
        {options.map((option) => (
          <li key={option.key} className="min-w-0">
            <button
              type="button"
              aria-pressed={option.key === value}
              onClick={() => onPick(option.key)}
              className="grid min-h-14 w-full gap-0.5 rounded-xl border border-border px-3 py-2 text-left transition-colors hover:bg-accent/40 aria-pressed:border-primary/60 aria-pressed:bg-accent/60"
            >
              <span className="truncate text-sm font-semibold">{option.title}</span>
              <span className="truncate text-xs text-muted-foreground">{option.note}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** How far the run has come. */
export function Progress({
  steps,
  reached,
  refused = false,
}: {
  steps: readonly string[];
  reached: number;
  /** The step after the last one reached said no. */
  refused?: boolean;
}) {
  return (
    <ol aria-label="Progress" className="grid grid-flow-col gap-2">
      {steps.map((step, index) => (
        <li key={step} className="grid min-w-0 content-start gap-1.5">
          <span
            aria-hidden
            className={cn(
              "h-1 rounded-full transition-colors duration-500",
              index < reached ? "bg-primary" : "bg-muted-foreground/25",
              refused && index === reached && "bg-warning",
            )}
          />
          <span className="text-xs font-medium">
            {step}
            {index < reached && <span className="sr-only"> (done)</span>}
            {refused && index === reached && <span className="sr-only"> (refused)</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function Bubble({ from, children }: { from: "you" | "app"; children: ReactNode }) {
  return (
    <p
      className={cn(
        "max-w-[90%] animate-in rounded-2xl px-4 py-2.5 text-sm fade-in slide-in-from-bottom-1",
        from === "you" ? "justify-self-start bg-accent" : "justify-self-end border border-border",
      )}
    >
      <span className="sr-only">{from === "you" ? "You: " : "Assistant: "}</span>
      {children}
    </p>
  );
}

/** The card on the right that waits for a yes. */
export function Ask({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="grid content-start gap-3 rounded-xl border border-border bg-background p-4">
      <p className="text-sm font-semibold">{title}</p>
      {children}
    </div>
  );
}
