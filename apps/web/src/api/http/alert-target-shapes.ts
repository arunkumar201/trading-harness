import type { AlertTarget } from "../types";
import { flag, list, nullable, object, oneOf, text } from "./decode";

const targets = list(
  object<AlertTarget>({
    channel: oneOf(["email", "webhook", "telegram"] as const),
    available: flag,
    set: flag,
    enabled: flag,
    confirmed: flag,
    shown: nullable(text),
  }),
);

export const alertTargets = object({ targets });
export const newSigningKey = object({ signing_key: text });
