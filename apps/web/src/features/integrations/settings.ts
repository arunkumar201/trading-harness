import type { Integration, SettingField, SettingValue } from "@/api/types";

/** What stands in the form: a switch, or text until it is saved. */
export type Draft = Record<string, boolean | string>;

const toText = (value: SettingValue): boolean | string => {
  if (typeof value === "boolean") return value;
  return Array.isArray(value) ? value.join(", ") : `${value}`;
};

export const draftOf = ({ fields, settings }: Integration): Draft =>
  Object.fromEntries(fields.map(({ name }) => [name, toText(settings[name] ?? "")]));

/** Why a field can't be saved. The backend checks again, and knows every rule. */
export function problemOf(field: SettingField, typed: boolean | string): string | null {
  if (typeof typed === "boolean" || (field.type !== "number" && field.type !== "integer")) {
    return null;
  }
  const value = Number(typed);
  if (!typed.trim() || !Number.isFinite(value)) return "Enter a number.";
  if (field.type === "integer" && !Number.isInteger(value)) return "Enter a whole number.";
  if (field.minimum !== null && value < field.minimum) return `Enter ${field.minimum} or more.`;
  if (field.maximum !== null && value > field.maximum) return `Enter ${field.maximum} or less.`;
  return null;
}

const toValue = ({ type }: SettingField, typed: boolean | string): SettingValue => {
  if (typeof typed === "boolean") return typed;
  if (type === "number" || type === "integer") return Number(typed);
  if (type !== "array") return typed;
  return typed
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
};

/** Only the fields that differ from what is saved. */
export function changedSettings(
  integration: Integration,
  draft: Draft,
): Record<string, SettingValue> {
  const saved = draftOf(integration);
  return Object.fromEntries(
    integration.fields
      .filter(({ name }) => draft[name] !== saved[name])
      .map((field) => [field.name, toValue(field, draft[field.name] ?? "")]),
  );
}
