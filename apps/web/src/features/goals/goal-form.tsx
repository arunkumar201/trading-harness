import { type SubmitEvent, useId, useState } from "react";

import { errorMessage } from "@/api/client";
import { useCreateGoal } from "@/api/goal-queries";
import { useRefusal } from "@/api/roles";
import type { GoalList } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { indiaDay } from "@/lib/india-day";

import { WEEKDAYS } from "./words";

const EXAMPLE =
  "Each evening, check my watchlist and my connected brokers and tell me what changed";
const DAILY = "daily";
const MOST_DAYS = 90;
const USUAL_DAYS = 30;

export function GoalForm({ onSaved }: { onSaved: (list: GoalList) => void }) {
  const id = useId();
  const create = useCreateGoal();
  const refusal = useRefusal("trader", "Setting a goal");
  const [text, setText] = useState("");
  const [day, setDay] = useState(DAILY);
  const [at, setAt] = useState("18:00");
  const [openedAt] = useState(Date.now);
  const [endsOn, setEndsOn] = useState(indiaDay(openedAt, USUAL_DAYS));

  const save = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (create.isPending) return;
    create.mutate(
      { text: text.trim(), at, weekday: day === DAILY ? null : Number(day), ends_on: endsOn },
      { onSuccess: onSaved },
    );
  };

  return (
    <section aria-labelledby={`${id}-title`} className="grid max-w-2xl gap-4">
      <div className="grid gap-1">
        <h3 id={`${id}-title`} className="text-base font-semibold">
          New goal
        </h3>
        <p className="max-w-prose text-muted-foreground">
          The assistant looks at it by itself and writes you a report. It only reads: it can’t place
          or draft an order, and what it suggests waits for your press.
        </p>
      </div>
      {refusal ? (
        <p>{refusal}</p>
      ) : (
        <form aria-label="New goal" onSubmit={save} className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-text`}>What should it look at?</Label>
            <textarea
              id={`${id}-text`}
              value={text}
              onChange={(event) => setText(event.target.value)}
              required
              minLength={3}
              maxLength={1000}
              rows={3}
              placeholder={EXAMPLE}
              aria-describedby={`${id}-help`}
              className="field-sizing-content min-h-20 w-full resize-none rounded-md border border-input bg-background px-3 py-2 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50"
            />
            <p id={`${id}-help`} className="text-xs text-muted-foreground">
              Mention alerts or your watchlist if you want suggestions for them.
            </p>
          </div>
          <div className="flex flex-wrap gap-4">
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-day`}>How often</Label>
              <Select value={day} onValueChange={setDay}>
                <SelectTrigger id={`${id}-day`} className="w-44">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent position="popper">
                  <SelectItem value={DAILY}>Every day</SelectItem>
                  {WEEKDAYS.map((name, index) => (
                    <SelectItem key={name} value={String(index)}>
                      Every {name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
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
          {create.error && (
            <p role="alert" className="text-destructive">
              {errorMessage(create.error)}
            </p>
          )}
          <Button type="submit" size="sm" disabled={create.isPending} className="w-fit">
            Save goal
          </Button>
        </form>
      )}
    </section>
  );
}
