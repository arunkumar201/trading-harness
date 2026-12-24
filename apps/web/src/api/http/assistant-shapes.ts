import type { AssistantSettings } from "../types";
import { nullable, number, object, text } from "./decode";

export const assistantSettings = object<AssistantSettings>({
  instructions: text,
  max_steps: nullable(number),
  max_tokens: nullable(number),
  most_steps: number,
  most_tokens: number,
  model: nullable(text),
});
