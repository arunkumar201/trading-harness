import { ArrowBigUpDashIcon, EyeIcon, EyeOffIcon } from "lucide-react";
import { type KeyboardEvent, type ReactNode, type Ref, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

interface Props {
  label: string;
  ref: Ref<HTMLInputElement>;
  autoComplete: "current-password" | "new-password";
  readOnly?: boolean;
  hint?: ReactNode;
  error?: string | null;
  /** On the same line as the label. */
  aside?: ReactNode;
  className?: string;
  onInput?: (value: string) => void;
}

/** What is typed stays in the field and out of React state, so it is gone once the field is. */
export function PasswordField({
  label,
  ref,
  autoComplete,
  readOnly = false,
  hint,
  error,
  aside,
  className,
  onInput,
}: Props) {
  const id = useId();
  const [shown, setShown] = useState(false);
  const [capsLock, setCapsLock] = useState(false);
  const watchCapsLock = (event: KeyboardEvent) =>
    setCapsLock(
      event.getModifierState("CapsLock") !== (event.type === "keydown" && event.key === "CapsLock"),
    );
  const about = [error && `${id}-error`, capsLock && `${id}-caps`, hint && `${id}-hint`].filter(
    Boolean,
  );
  return (
    <div className="grid gap-1.5">
      <div className="flex items-baseline justify-between gap-2">
        <Label htmlFor={id}>{label}</Label>
        {aside}
      </div>
      <div className="relative">
        <Input
          ref={ref}
          id={id}
          type={shown ? "text" : "password"}
          autoComplete={autoComplete}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          maxLength={1024}
          readOnly={readOnly}
          aria-invalid={Boolean(error)}
          aria-describedby={about.join(" ") || undefined}
          onKeyDown={watchCapsLock}
          onKeyUp={watchCapsLock}
          onBlur={() => setCapsLock(false)}
          onInput={(event) => onInput?.(event.currentTarget.value)}
          className={cn("pr-10", className)}
        />
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          // Not "Show password": that would give two things on the page the name of the field.
          aria-label={shown ? "Hide characters" : "Show characters"}
          title={shown ? "Hide characters" : "Show characters"}
          onClick={() => setShown(!shown)}
          className="absolute inset-y-0 right-1.5 my-auto size-7 text-muted-foreground"
        >
          {shown ? (
            <EyeOffIcon aria-hidden className="size-4" />
          ) : (
            <EyeIcon aria-hidden className="size-4" />
          )}
        </Button>
      </div>
      {capsLock && (
        <p id={`${id}-caps`} role="status" className="flex items-center gap-1 text-sample">
          <ArrowBigUpDashIcon aria-hidden className="size-4" /> Caps Lock is on.
        </p>
      )}
      {error && (
        <p id={`${id}-error`} role="alert" className="text-destructive">
          {error}
        </p>
      )}
      {hint && (
        <div id={`${id}-hint`} className="text-muted-foreground">
          {hint}
        </div>
      )}
    </div>
  );
}
