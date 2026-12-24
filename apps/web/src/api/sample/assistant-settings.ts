import { ApiError } from "../client";
import type {
  AssistantSettings,
  AssistantSkill,
  AssistantSkills,
  AssistantTool,
  AssistantWishes,
  SkillDraft,
} from "../types";
import { isRecord, JsonStore } from "./storage";

const areWishes = (value: unknown): value is AssistantWishes =>
  isRecord(value) && typeof value["instructions"] === "string";

const TOOLS: Omit<AssistantTool, "on">[] = [
  { name: "get_quote", description: "The latest price of a stock.", effect: "read" },
  { name: "get_market_overview", description: "How the market moved.", effect: "read" },
  {
    name: "draft_paper_order",
    description: "Drafts a paper order to confirm.",
    effect: "simulate",
  },
];

const MOST_SKILLS = 20;

const areSkills = (value: unknown): value is AssistantSkill[] =>
  Array.isArray(value) && value.every((one) => isRecord(one) && typeof one["body"] === "string");

/** Kept in the browser. There is no model behind the sample, so nothing reads them. */
export class SampleAssistantSettings {
  private readonly store: JsonStore<AssistantWishes>;
  private wishes: AssistantWishes;
  private readonly skillStore: JsonStore<AssistantSkill[]>;
  private kept: AssistantSkill[];
  private readonly off = new Set<string>(); // until the page is reloaded

  constructor(storage: Storage | null) {
    this.store = new JsonStore(storage, "harness.sample.assistant", 1, areWishes);
    this.wishes = this.store.load() ?? { instructions: "", max_steps: null, max_tokens: null };
    this.skillStore = new JsonStore(storage, "harness.sample.skills", 1, areSkills);
    this.kept = this.skillStore.load() ?? [];
  }

  get(): AssistantSettings {
    return { ...this.wishes, most_steps: 6, most_tokens: 200_000, model: null };
  }

  save(wishes: AssistantWishes): AssistantSettings {
    this.wishes = { ...wishes };
    this.store.save(this.wishes);
    return this.get();
  }

  tools(): AssistantTool[] {
    return TOOLS.map((tool) => ({ ...tool, on: !this.off.has(tool.name) }));
  }

  switch(name: string, on: boolean): AssistantTool[] {
    if (!TOOLS.some((tool) => tool.name === name)) {
      throw new ApiError("not_found", "There is no tool with that name.", 404);
    }
    if (on) this.off.delete(name);
    else this.off.add(name);
    return this.tools();
  }

  skills(): AssistantSkills {
    return { skills: this.kept, most: MOST_SKILLS };
  }

  saveSkill(id: string | null, draft: SkillDraft): AssistantSkills {
    if (this.kept.some((skill) => skill.name === draft.name && skill.id !== id)) {
      throw new ApiError("conflict", "You already have a skill with that name.", 409);
    }
    if (id === null && this.kept.length >= MOST_SKILLS) {
      throw new ApiError("conflict", `You can keep ${MOST_SKILLS} skills. Delete one.`, 409);
    }
    const saved = { ...draft, id: id ?? crypto.randomUUID() };
    const others = this.kept.filter((skill) => skill.id !== saved.id);
    return this.keep([...others, saved].sort((a, b) => a.name.localeCompare(b.name)));
  }

  removeSkill(id: string): AssistantSkills {
    return this.keep(this.kept.filter((skill) => skill.id !== id));
  }

  private keep(skills: AssistantSkill[]): AssistantSkills {
    this.kept = skills;
    this.skillStore.save(skills);
    return this.skills();
  }
}
