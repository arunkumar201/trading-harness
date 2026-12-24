import type {
  AssistantFact,
  AssistantMemory,
  AssistantSettings,
  AssistantSkill,
  AssistantSkills,
  AssistantTool,
} from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

export const assistantSettings = object<AssistantSettings>({
  instructions: text,
  max_steps: nullable(number),
  max_tokens: nullable(number),
  most_steps: number,
  most_tokens: number,
  model: nullable(text),
});

export const assistantTools = object<{ tools: AssistantTool[] }>({
  tools: list(
    object<AssistantTool>({
      name: text,
      description: text,
      effect: oneOf(["read", "simulate", "act", "admin"]),
      on: flag,
    }),
  ),
});

export const assistantSkills = object<AssistantSkills>({
  skills: list(object<AssistantSkill>({ id: text, name: text, description: text, body: text })),
  most: number,
});

export const assistantMemory = object<AssistantMemory>({
  facts: list(object<AssistantFact>({ id: text, fact: text })),
  most: number,
});
