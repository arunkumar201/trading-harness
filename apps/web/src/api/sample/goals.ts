import { indiaDay, indiaTime, weekdayOf } from "@/lib/india-day";

import { ApiError } from "../client";
import type { ChatToolCall, Goal, GoalList, GoalReport, GoalRun, NewGoal } from "../types";
import { answer, type ChatBackend } from "./chat/answers";
import { readPlain } from "./chat/plain";
import { runTool } from "./chat/stream";
import { newId } from "./ids";
import { isRecord, JsonStore } from "./storage";

const MOST_ACTIVE = 5;
const MOST_DAYS = 90;
const MOST_REPORTS = 30;
const NO_MODEL =
  "No AI model is connected to this sample, so this is a fixed summary and not an answer to the words of your goal.";

interface Saved extends Omit<Goal, "state" | "next_run_at" | "newest_run"> {
  paused: boolean;
  /** Made, or taken up again: a time before that is not run. */
  active_since: number;
  /** The last day it ran by the clock. */
  ran_on: string | null;
  runs: GoalReport[];
}

const areGoals = (value: unknown): value is Saved[] =>
  Array.isArray(value) &&
  value.every(
    (item: unknown) =>
      isRecord(item) &&
      ["id", "text", "at", "ends_on"].every((name) => typeof item[name] === "string") &&
      Array.isArray(item["runs"]) &&
      item["runs"].every((run) => isRecord(run) && Array.isArray(run["tool_calls"])),
  );

const refuse = (message: string, status = 409): never => {
  throw new ApiError(
    status === 404 ? "not_found" : status === 422 ? "invalid_request" : "conflict",
    message,
    status,
  );
};

/**
 * Goals without a server. There is no worker, so what was due today is run when somebody looks.
 * Like the real ones, a run only reads and suggests: it never drafts an order.
 */
export class SampleGoals {
  private readonly store: JsonStore<Saved[]>;
  private readonly now: () => number;
  private readonly api: ChatBackend;
  private items: Saved[];

  constructor(storage: Storage | null, now: () => number, api: ChatBackend) {
    this.store = new JsonStore(storage, "harness.sample.goals", 1, areGoals);
    this.now = now;
    this.api = api;
    // Goals kept before there could be several weekdays had one `weekday`, or null.
    this.items = (this.store.load() ?? []).map((item) => {
      const { weekday, ...rest } = item as Saved & { weekday?: number | null };
      return { ...rest, weekdays: rest.weekdays ?? (weekday == null ? [] : [weekday]) };
    });
  }

  async list(): Promise<GoalList> {
    const today = indiaDay(this.now());
    for (const { id, at, active_since, ran_on } of this.items) {
      const slot = indiaTime(today, at);
      const isDue = slot <= this.now() && slot >= active_since && ran_on !== today;
      if (!isDue || !this.runsOn(this.find(id), today)) continue;
      this.change(id, { ran_on: today });
      await this.report(id, true);
    }
    return { goals: this.items.map((item) => this.shown(item)), most_active: MOST_ACTIVE };
  }

  create(asked: NewGoal): Promise<GoalList> {
    const { text: words, at, weekdays, ends_on } = this.checked(asked);
    this.checkRoom();
    const goal: Saved = {
      id: newId("goal"),
      text: words,
      at,
      weekdays,
      ends_on,
      created_at: new Date(this.now()).toISOString(),
      paused: false,
      active_since: this.now(),
      ran_on: null,
      runs: [],
    };
    this.keep([...this.items, goal]);
    return this.list();
  }

  update(id: string, asked: NewGoal): Promise<GoalList> {
    const goal = this.find(id);
    const next = this.checked(asked);
    const over = goal.ends_on < indiaDay(this.now());
    if (over && !goal.paused) this.checkRoom();
    const moved = over || next.at !== goal.at || String(next.weekdays) !== String(goal.weekdays);
    this.change(id, moved ? { ...next, active_since: this.now() } : next);
    return this.list();
  }

  pause(id: string, paused: boolean): Promise<GoalList> {
    const goal = this.find(id);
    if (!paused && goal.paused) {
      this.checkNotOver(goal);
      this.checkRoom();
    }
    this.change(id, paused ? { paused } : { paused, active_since: this.now() });
    return this.list();
  }

  remove(id: string): Promise<GoalList> {
    this.find(id);
    this.keep(this.items.filter((item) => item.id !== id));
    return this.list();
  }

  async run(id: string): Promise<GoalRun[]> {
    this.checkNotOver(this.find(id));
    await this.report(id, false);
    return this.runs(id);
  }

  runs(id: string): GoalRun[] {
    return this.find(id).runs.map(summaryOf);
  }

  get(id: string, run: string): GoalReport {
    const found = this.find(id).runs.find((item) => item.id === run);
    return found ? structuredClone(found) : refuse("There is no report with that id.", 404);
  }

  private async report(id: string, scheduled: boolean): Promise<void> {
    const created_at = new Date(this.now()).toISOString();
    const { instruments } = await this.api.listInstruments();
    const asked = readPlain(
      this.find(id).text,
      instruments.map(({ symbol }) => symbol),
    );
    const parts = [NO_MODEL];
    const tool_calls: ChatToolCall[] = [];
    const suggests = asked?.kind === "alert" || asked?.kind === "watchlist";
    for (const command of [
      { kind: "market" } as const,
      { kind: "portfolio" } as const,
      ...(suggests ? [asked] : []),
    ]) {
      const reply = await answer(command, this.api, undefined);
      if (!("tool" in reply)) continue;
      const { record, text } = await runTool(reply.tool, newId("call"), undefined);
      tool_calls.push(record);
      parts.push(text);
    }
    const run: GoalReport = {
      id: newId("run"),
      scheduled,
      status: "done",
      error: null,
      created_at,
      finished_at: new Date(this.now()).toISOString(),
      report: parts.join("\n\n"),
      tool_calls,
    };
    // Deleted meanwhile: then nobody wants the report.
    const goal = this.items.find((item) => item.id === id);
    if (goal) this.change(id, { runs: [run, ...goal.runs].slice(0, MOST_REPORTS) });
  }

  private shown(goal: Saved): Goal {
    const { paused, active_since: _, ran_on, runs, ...rest } = goal;
    const today = indiaDay(this.now());
    const state = goal.ends_on < today ? "ended" : paused ? "paused" : "active";
    const next = Array.from({ length: 8 }, (_, n) => indiaDay(this.now(), n)).find(
      (day) => day !== ran_on && this.runsOn(goal, day) && indiaTime(day, goal.at) > this.now(),
    );
    return {
      ...rest,
      state,
      next_run_at: next ? new Date(indiaTime(next, goal.at)).toISOString() : null,
      newest_run: runs[0] ? summaryOf(runs[0]) : null,
    };
  }

  private runsOn({ paused, weekdays, ends_on }: Saved, day: string): boolean {
    const on = !weekdays.length || weekdays.includes(weekdayOf(day));
    return !paused && day <= ends_on && on;
  }

  /** The goal as it is kept, or a refusal. */
  private checked({ text, at, weekdays, ends_on }: NewGoal): NewGoal {
    const words = text.trim();
    if (words.length < 3) refuse("Write what to look at.", 422);
    if (words.startsWith("/")) refuse("Write the goal in words. Commands don't work.", 422);
    if (ends_on < indiaDay(this.now()) || ends_on > indiaDay(this.now(), MOST_DAYS)) {
      refuse(`Choose a last day within ${MOST_DAYS} days from today.`, 422);
    }
    const days = [...new Set(weekdays)].sort((a, b) => a - b);
    return { text: words, at, weekdays: days.length === 7 ? [] : days, ends_on };
  }

  private checkRoom(): void {
    const today = indiaDay(this.now());
    const active = this.items.filter(({ paused, ends_on }) => !paused && ends_on >= today);
    if (active.length >= MOST_ACTIVE) {
      refuse(`Pause or delete a goal first. ${MOST_ACTIVE} at once is the most.`);
    }
  }

  private checkNotOver({ ends_on }: Saved): void {
    if (ends_on < indiaDay(this.now())) refuse("This goal has ended. Make a new one.");
  }

  private find(id: string): Saved {
    return (
      this.items.find((item) => item.id === id) ?? refuse("There is no goal with that id.", 404)
    );
  }

  private change(id: string, change: Partial<Saved>): void {
    this.keep(this.items.map((item) => (item.id === id ? { ...item, ...change } : item)));
  }

  private keep(items: Saved[]): void {
    this.items = items;
    this.store.save(items);
  }
}

function summaryOf(run: GoalReport): GoalRun {
  const { id, scheduled, status, error, created_at, finished_at } = run;
  return { id, scheduled, status, error, created_at, finished_at };
}
