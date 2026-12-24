import type { AlertChoices, AlertTarget } from "../types";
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

const kind = oneOf(["stop", "price", "news", "feed", "account", "forecast"] as const);

export const alertChoices = object<AlertChoices>({
  kinds: list(object({ kind, in_app: flag, email: flag })),
  always_in_app: list(kind),
  quiet: nullable(object({ start: text, end: text })),
  time_zone: text,
  address: nullable(text),
  confirmed: flag,
  can_mail: flag,
});

export const alertTargets = object({ targets });
export const newSigningKey = object({ signing_key: text });
