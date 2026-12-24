import { type RefObject, type SubmitEvent, useId, useState } from "react";

import type { DailySource } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

interface Props {
  sources: { source: DailySource["source"]; name: string }[];
  busy: boolean;
  button: RefObject<HTMLButtonElement | null>;
  onLoad: (source: DailySource["source"], start: string, end: string) => void;
}

/** Asks for the prices of past days. Days that are there already are not loaded again. */
export function BackfillForm({ sources, busy, button, onLoad }: Props) {
  const id = useId();
  const [asked, setAsked] = useState<DailySource["source"] | null>(null);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  // A real source first: nobody opens this to load samples.
  const preferred = sources.find(({ source }) => source !== "sample") ?? sources[0];
  const source = sources.find((one) => one.source === asked)?.source ?? preferred?.source;

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!source) return;
    if (!start || !end) return setProblem("Pick the first and the last day.");
    if (start > end) return setProblem("The first day must not be after the last.");
    setProblem(null);
    onLoad(source, start, end);
  };
  return (
    <form
      noValidate
      aria-label="Load past days"
      onSubmit={submit}
      className="flex flex-wrap items-end gap-2"
    >
      <div className="grid gap-1">
        <Label htmlFor={`${id}-source`} className="text-xs">
          Load past days of
        </Label>
        <select
          id={`${id}-source`}
          value={source}
          onChange={(event) =>
            setAsked(sources.find((one) => one.source === event.target.value)?.source ?? null)
          }
          className="h-8 rounded-md border bg-background px-2 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {sources.map((one) => (
            <option key={one.source} value={one.source}>
              {one.name}
            </option>
          ))}
        </select>
      </div>
      <Day id={`${id}-start`} label="From" value={start} onChange={setStart} />
      <Day id={`${id}-end`} label="To" value={end} onChange={setEnd} />
      <Button ref={button} type="submit" size="sm" disabled={busy}>
        {busy ? "Asking" : "Load"}
      </Button>
      {problem && (
        <p role="alert" className="w-full text-destructive">
          {problem}
        </p>
      )}
    </form>
  );
}

function Day({
  id,
  label,
  value,
  onChange,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="grid gap-1">
      <Label htmlFor={id} className="text-xs">
        {label}
      </Label>
      <Input
        id={id}
        type="date"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-8 w-36 text-xs"
      />
    </div>
  );
}
