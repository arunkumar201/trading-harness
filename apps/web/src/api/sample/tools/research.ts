import { formatDate, formatInr, formatPercent } from "@/lib/format";
import { labelOf } from "@/lib/instrument";

import { ApiError } from "../../client";
import type {
  ResearchPlan,
  ResearchEvent,
  ResearchOptions,
  ResearchReport,
  ResearchSide,
  ResearchStatus,
  ToolResult,
} from "../../types";
import { wait } from "../async";
import { sampleEvents } from "../events";
import { newId } from "../ids";
import type { SampleMarket } from "../market/market";
import { isoDate } from "../market/session";
import { at, toRupees } from "../money";
import { isRecord, JsonStore } from "../storage";

/**
 * Research in the shape of packages/research, without its AI model: a report lists facts about the
 * simulated prices. A run moves on by the clock alone, so nothing has to run in the background.
 */

interface SavedRun {
  run_id: string;
  symbol: string;
  question: string;
  created_at: string;
  cancelled: boolean;
  /** Researchers the person left out. */
  skip?: string[];
}

const QUEUED_MS = 1000;
const DONE_MS = 5000;
const MAX_RUNS = 20;
const SOURCE = "Research agents";
const STEPS = ["price", "market", "company", "news", "risk", "strategy", "forecast", "review"];

const areRuns = (value: unknown): value is SavedRun[] =>
  Array.isArray(value) && value.every((run) => isRecord(run) && typeof run["run_id"] === "string");

const RESEARCHERS = ["price", "market", "company", "news", "risk"];
const ALWAYS = new Set(["price", "risk"]);
const refused = (message: string): ApiError => new ApiError("tool_error", message, 400);

export class SampleResearch {
  readonly market: SampleMarket;
  private readonly now: () => number;
  private readonly store: JsonStore<SavedRun[]>;
  /** Newest first. */
  private runs: SavedRun[];

  constructor(market: SampleMarket, storage: Storage | null, now: () => number) {
    this.market = market;
    this.now = now;
    this.store = new JsonStore(storage, "harness.sample.research", 1, areRuns);
    this.runs = this.store.load() ?? [];
  }

  plan({ symbol, question = "" }: { symbol: string; question?: string }): ToolResult {
    this.check(symbol);
    const plan: ResearchPlan = {
      symbol,
      question: question.trim(),
      steps: RESEARCHERS.map((name) => ({
        name,
        title: `${name.charAt(0).toUpperCase()}${name.slice(1)}`,
        does: "Reads the sample data",
        sources: ["Simulated prices"],
        optional: !ALWAYS.has(name),
      })),
      reviewer: "A reviewer then checks every claim.",
      gaps: ["This sample uses made-up data and no AI model."],
      cost: "Free: no AI model is used.",
    };
    return { ...this.result(`A research plan for ${labelOf(symbol)}.`), data: { plan } };
  }

  start({
    symbol,
    question = "",
    researchers,
  }: {
    symbol: string;
    question?: string;
    researchers?: string[];
  }): ToolResult {
    this.check(symbol);
    const run: SavedRun = {
      run_id: newId("sample-research"),
      symbol,
      question: question.trim(),
      created_at: new Date(this.now()).toISOString(),
      cancelled: false,
      skip: researchers
        ? RESEARCHERS.filter((name) => !ALWAYS.has(name) && !researchers.includes(name))
        : [],
    };
    this.save([run, ...this.runs].slice(0, MAX_RUNS));
    return this.answer(`Research on ${labelOf(symbol)} started. Run id ${run.run_id}.`, run);
  }

  /** No model, so there is no committee and nothing costs money. */
  options(): ResearchOptions {
    const terms = { max_cost_usd: 0, rounds: 1, runs_per_day: MAX_RUNS };
    return {
      model: null,
      depths: [
        { ...terms, depth: "standard", open: true, reason: null },
        {
          ...terms,
          depth: "committee",
          open: false,
          reason: "The committee needs an AI model, and the sample has none.",
        },
      ],
    };
  }

  /** The same steps as the backend's, by the clock. */
  async *follow(run_id: string, signal?: AbortSignal): AsyncGenerator<ResearchEvent> {
    const { created_at, skip = [] } = this.require(run_id);
    const started = Date.parse(created_at) + QUEUED_MS;
    const steps = STEPS.filter((name) => !skip.includes(name));
    let id = 0;
    const step = (name: string, state: "working" | "done", at: number): ResearchEvent => ({
      type: "step",
      step: { id: ++id, step: name, state, detail: "", at: new Date(at).toISOString() },
    });
    yield { type: "run", status: this.status(run_id), steps };
    const each = (DONE_MS - QUEUED_MS) / steps.length;
    for (const [i, name] of steps.entries()) {
      for (const [state, at] of [
        ["working", started + i * each],
        ["done", started + (i + 1) * each],
      ] as const) {
        // oxlint-disable-next-line no-await-in-loop -- one step after the other is the point
        await wait(at - this.now(), signal);
        if (this.status(run_id) === "cancelled") {
          yield { type: "run", status: "cancelled", steps };
          return;
        }
        yield step(name, state, at);
      }
    }
    yield { type: "run", status: this.status(run_id), steps };
  }

  list({ limit = 10 }: { limit?: number }): ToolResult {
    const runs = this.runs.slice(0, limit).map((run) => ({
      run_id: run.run_id,
      symbol: run.symbol,
      question: run.question,
      depth: "standard",
      status: this.status(run.run_id),
      created_at: run.created_at,
    }));
    return { ...this.result(`${runs.length} research runs.`), data: { runs } };
  }

  report({ run_id }: { run_id: string }): ToolResult {
    const run = this.require(run_id);
    const status = this.status(run_id);
    if (status !== "done") {
      return this.answer(`Research on ${labelOf(run.symbol)} is ${status}.`, run);
    }
    const report = this.write(run);
    const { data, ...rest } = this.answer(
      `Research on ${labelOf(run.symbol)}: ${report.claims.length} claims.`,
      run,
    );
    return { ...rest, data: { ...data, ...report } };
  }

  cancel({ run_id }: { run_id: string }): ToolResult {
    const run = this.require(run_id);
    const isOver = this.status(run_id) === "done";
    if (!isOver) {
      this.save(this.runs.map((item) => (item === run ? { ...run, cancelled: true } : item)));
    }
    const state = isOver ? "had already finished" : "was stopped";
    return this.answer(`Research on ${labelOf(run.symbol)} ${state}.`, run);
  }

  private status(id: string): ResearchStatus {
    const { cancelled, created_at } = this.require(id);
    if (cancelled) return "cancelled";
    const age = this.now() - Date.parse(created_at);
    if (age < QUEUED_MS) return "queued";
    return age < DONE_MS ? "running" : "done";
  }

  private write({ symbol, question, created_at }: SavedRun): ResearchReport {
    const { close } = this.market.daily(symbol);
    const last = close.length - 1;
    const session = at(this.market.days, this.market.days.length - 1);
    const day = isoDate(session);
    const change = (at(close, last) / at(close, last - 5) - 1) * 100;
    const name = labelOf(symbol);
    const [event] = sampleEvents(session, 1).events;
    const prices = {
      sources: ["price-1"],
      agent: "price",
      opinion: false,
      note: null,
      confidence: "high" as const,
    };
    const facts: { text: string; side: ResearchSide }[] = [
      {
        side: "neutral",
        text: `${name} closed at ${formatInr(toRupees(at(close, last)))} on ${formatDate(day)}.`,
      },
      {
        side: change > 0 ? "for" : change < 0 ? "against" : "neutral",
        text: `${name} changed ${formatPercent(change)} over the past five sessions.`,
      },
    ];
    const points = (["for", "against"] as const).map((side) => {
      const fact = facts.find((item) => item.side === side);
      if (fact) return `What speaks ${side} ${name}: ${fact.text}`;
      return `Nothing found here speaks ${side} ${name}.`;
    });
    const headline = event?.title ?? "Sample: no news today";
    const source = { url: null, available_at: created_at, synthetic: true };
    return {
      symbol,
      question,
      created_at,
      model: "facts only (no AI model)",
      claims: [
        ...facts.map((fact) => ({ ...fact, ...prices })),
        {
          text: headline,
          sources: ["news-1"],
          agent: "news",
          opinion: true,
          note: "Rests on headlines only, which are not checked facts.",
          side: "neutral",
          confidence: "low",
        },
      ],
      sources: [
        {
          ...source,
          id: "price-1",
          title: `${name} prices to ${formatDate(day)}`,
          quote: facts.map(({ text }) => text).join(" "),
          as_of: day,
          provider: "Simulated prices",
        },
        {
          ...source,
          id: "news-1",
          title: headline,
          quote: headline,
          as_of: event?.occurred_at ?? null,
          provider: "Sample events",
        },
      ],
      removed: [],
      warnings: [
        "Some sources are made-up sample data, not real market information.",
        "No AI model is connected, so this lists what was found without analysing it.",
      ],
      points_to_weigh: points,
      synthetic: true,
      debate: null,
    };
  }

  private check(symbol: string): void {
    if (!this.market.has(symbol)) throw refused(`There is no stock called ${symbol} here.`);
  }

  private require(id: string): SavedRun {
    const found = this.runs.find(({ run_id }) => run_id === id);
    if (!found) throw refused(`There is no research run with the id ${id}.`);
    return found;
  }

  private save(runs: SavedRun[]): void {
    this.runs = runs;
    this.store.save(runs);
  }

  private answer(summary: string, { run_id }: SavedRun): ToolResult {
    return { ...this.result(summary), data: { run_id, status: this.status(run_id) } };
  }

  private result(summary: string): ToolResult {
    const as_of = new Date(this.now()).toISOString();
    return { summary, data: {}, source: SOURCE, as_of, synthetic: true };
  }
}
