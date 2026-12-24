import type { AssistantSettings, AssistantWishes } from "../types";
import { isRecord, JsonStore } from "./storage";

const areWishes = (value: unknown): value is AssistantWishes =>
  isRecord(value) && typeof value["instructions"] === "string";

/** Kept in the browser. There is no model behind the sample, so nothing reads them. */
export class SampleAssistantSettings {
  private readonly store: JsonStore<AssistantWishes>;
  private wishes: AssistantWishes;

  constructor(storage: Storage | null) {
    this.store = new JsonStore(storage, "harness.sample.assistant", 1, areWishes);
    this.wishes = this.store.load() ?? { instructions: "", max_steps: null, max_tokens: null };
  }

  get(): AssistantSettings {
    return { ...this.wishes, most_steps: 6, most_tokens: 200_000, model: null };
  }

  save(wishes: AssistantWishes): AssistantSettings {
    this.wishes = { ...wishes };
    this.store.save(this.wishes);
    return this.get();
  }
}
