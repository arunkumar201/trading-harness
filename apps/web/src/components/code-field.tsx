import { type RefObject, useEffect, useId } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

interface Props {
  /** Gets the focus as soon as it shows: a code is the only thing asked for. */
  ref: RefObject<HTMLInputElement | null>;
  /** A recovery code has letters. The other kind is six digits from the app. */
  recovery?: boolean;
  readOnly?: boolean;
  error?: string | null;
  onComplete?: () => void;
}

/** A code for the second step of a sign-in. */
export function CodeField({ ref, recovery = false, readOnly = false, error, onComplete }: Props) {
  const id = useId();
  useEffect(() => ref.current?.focus(), [ref]);
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{recovery ? "Recovery code" : "Code from the app"}</Label>
      <Input
        ref={ref}
        id={id}
        inputMode={recovery ? "text" : "numeric"}
        autoComplete={recovery ? "off" : "one-time-code"}
        autoCapitalize="characters"
        spellCheck={false}
        maxLength={recovery ? 24 : 7}
        placeholder={recovery ? "XXXX-XXXX-XXXX-XXXX" : "123 456"}
        readOnly={readOnly}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? `${id}-error` : undefined}
        onInput={(event) => {
          if (!recovery && /^\d{3}\s?\d{3}$/.test(event.currentTarget.value)) onComplete?.();
        }}
        className={cn("h-10 text-base", recovery ? "tracking-wide uppercase" : "tracking-[0.3em]")}
      />
      {error && (
        <p id={`${id}-error`} role="alert" className="text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
