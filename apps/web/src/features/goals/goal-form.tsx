import { type SubmitEvent, useId, useState } from "react";

import { errorMessage } from "@/api/client";
import { useCreateGoal, useUpdateGoal } from "@/api/goal-queries";
import { useRefusal } from "@/api/roles";
import type { Goal, GoalList } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { indiaDay } from "@/lib/india-day";

import { WEEKDAYS, WORKDAYS } from "./words";

const EXAMPLE =
  "Each evening, check my watchlist and my connected brokers and tell me what changed";
const STARTERS = [
  ["Watchlist each evening", EXAMPLE],
  ["Morning market check", "Before the market opens, tell me how it ended and what to watch"],
  ["Weekly account review", "Once a week, sum up how my paper account and my brokers did"],
] as const;
const DAY_PRESETS = [
  ["Every day", []],
  ["Weekdays", WORKDAYS],
] as const;
const TIME_PRESETS = [
  ["08:30", "Before open"],
  ["16:00", "After close"],
  ["18:00", "Evening"],
] as const;
const MOST_DAYS = 90;
const USUAL_DAYS = 30;

interface GoalFormProps {
  /** The one to change. Without it, a new one is made. */
  goal?: Goal;
  onSaved: (list: GoalList) => void;
  onCancel?: () => void;
}

export function GoalForm({ goal, onSaved, onCancel }: GoalFormProps) {
  const id = useId();
  const create = useCreateGoal();
  const update = useUpdateGoal();
  const saving = goal ? update : create;
  const refusal = useRefusal("trader", "Setting a goal");
  const [text, setText] = useState(goal?.text ?? "");
  const [days, setDays] = useState<readonly number[]>(goal?.weekdays ?? []);
  const [at, setAt] = useState(goal?.at ?? "18:00");
  const [openedAt] = useState(Date.now);
  const [endsOn, setEndsOn] = useState(
    goal && goal.ends_on >= indiaDay(openedAt) ? goal.ends_on : indiaDay(openedAt, USUAL_DAYS),
  );
  const toggle = (index: number) =>
    setDays((on) =>
      on.includes(index)
        ? on.filter((other) => other !== index)
        : [...on, index].sort((a, b) => a - b),
    );

  const save = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (saving.isPending) return;
    const asked = { text: text.trim(), at, weekdays: [...days], ends_on: endsOn };
    if (goal) update.mutate({ id: goal.id, goal: asked }, { onSuccess: onSaved });
    else create.mutate(asked, { onSuccess: onSaved });
  };

  return (
    <section aria-labelledby={`${id}-title`} className="grid max-w-2xl gap-4">
      <div className="grid gap-1">
        <h3 id={`${id}-title`} className="text-base font-semibold">
          {goal ? "Edit goal" : "New goal"}
        </h3>
        <p className="max-w-prose text-muted-foreground">
          The assistant looks at it by itself and writes you a report. It only reads: it can’t place
          or draft an order, and what it suggests waits for your press.
        </p>
      </div>
      {refusal ? (
        <p>{refusal}</p>
      ) : (
        <form aria-label={goal ? "Edit goal" : "New goal"} onSubmit={save} className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-text`}>What should it look at?</Label>
            <Textarea
              id={`${id}-text`}
              value={text}
              onChange={(event) => setText(event.target.value)}
              required
              minLength={3}
              maxLength={1000}
              rows={3}
              placeholder={EXAMPLE}
              aria-describedby={`${id}-help`}
              className="min-h-20 resize-none"
            />
            {!goal && (
              <div role="group" aria-label="Starter texts" className="flex flex-wrap gap-1.5">
                {STARTERS.map(([name, words]) => (
                  <Button
                    key={name}
                    type="button"
                    size="xs"
                    variant="outline"
                    onClick={() => setText(words)}
                  >
                    {name}
                  </Button>
                ))}
              </div>
            )}
            <p id={`${id}-help`} className="text-xs text-muted-foreground">
              Mention alerts or your watchlist if you want suggestions for them.
            </p>
          </div>
          <fieldset className="grid gap-1.5">
            <legend className="mb-1.5 text-sm font-medium">How often</legend>
            <div className="flex flex-wrap gap-1.5">
              {DAY_PRESETS.map(([name, preset]) => (
                <Button
                  key={name}
                  type="button"
                  size="sm"
                  variant={String(days) === String(preset) ? "default" : "outline"}
                  aria-pressed={String(days) === String(preset)}
                  onClick={() => setDays(preset)}
                >
                  {name}
                </Button>
              ))}
            </div>
            <div className="flex flex-wrap gap-1.5">
              {WEEKDAYS.map((name, index) => (
                <Button
                  key={name}
                  type="button"
                  size="sm"
                  variant={days.includes(index) ? "default" : "outline"}
                  aria-pressed={days.includes(index)}
                  aria-label={name}
                  onClick={() => toggle(index)}
                >
                  {name.slice(0, 3)}
                </Button>
              ))}
            </div>
          </fieldset>
          <div className="flex flex-wrap gap-4">
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-at`}>Time in India</Label>
              <Input
                id={`${id}-at`}
                type="time"
                required
                value={at}
                onChange={(event) => setAt(event.target.value)}
                className="w-32"
              />
              <div role="group" aria-label="Usual times" className="flex flex-wrap gap-1.5">
                {TIME_PRESETS.map(([time, name]) => (
                  <Button
                    key={time}
                    type="button"
                    size="xs"
                    variant={at === time ? "default" : "outline"}
                    aria-pressed={at === time}
                    onClick={() => setAt(time)}
                  >
                    {name} {time}
                  </Button>
                ))}
              </div>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-end`}>Last day</Label>
              <Input
                id={`${id}-end`}
                type="date"
                required
                min={indiaDay(openedAt)}
                max={indiaDay(openedAt, MOST_DAYS)}
                value={endsOn}
                onChange={(event) => setEndsOn(event.target.value)}
                className="w-40"
              />
            </div>
          </div>
          {saving.error && (
            <p role="alert" className="text-destructive">
              {errorMessage(saving.error)}
            </p>
          )}
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={saving.isPending}>
              Save goal
            </Button>
            {onCancel && (
              <Button type="button" size="sm" variant="outline" onClick={onCancel}>
                Cancel
              </Button>
            )}
          </div>
        </form>
      )}
    </section>
  );
}
