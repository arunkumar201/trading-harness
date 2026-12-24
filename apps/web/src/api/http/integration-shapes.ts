import type {
  Integration,
  IntegrationState,
  IntegrationSummary,
  IntegrationTestResult,
  SettingField,
  SettingValue,
} from "../types";
import { type Decode, flag, list, nullable, number, object, oneOf, record, text } from "./decode";

const state = oneOf([
  "off",
  "needs_setup",
  "starting",
  "live",
  "degraded",
  "error",
] as const satisfies readonly IntegrationState[]);

export const integrationSummaries = object({
  integrations: list(object<IntegrationSummary>({ id: text, title: text, on: flag, state })),
});

const value: Decode<SettingValue> = (given, path) => {
  if (Array.isArray(given)) return list(text)(given, path);
  if (typeof given === "boolean" || typeof given === "number") return given;
  return text(given, path);
};

const settings: Decode<Record<string, SettingValue>> = (given, path) =>
  Object.fromEntries(
    Object.entries(record(given, path)).map(([name, item]) => [
      name,
      value(item, `${path}.${name}`),
    ]),
  );

const fieldShape = object<Omit<SettingField, "name" | "choices">>({
  title: text,
  description: nullable(text),
  type: oneOf(["string", "integer", "number", "boolean", "array"] as const),
  minimum: nullable(number),
  maximum: nullable(number),
});

/** The part of JSON Schema that the settings of an integration may use. */
const fields: Decode<SettingField[]> = (schema, path) => {
  const { properties = {} } = record(schema, path);
  return Object.entries(record(properties, `${path}.properties`)).map(([name, given]) => {
    const where = `${path}.${name}`;
    const field = record(given, where);
    const choices = field["enum"] ?? (field["const"] === undefined ? undefined : [field["const"]]);
    return { name, ...fieldShape(field, where), choices: nullable(list(text))(choices, where) };
  });
};

const shape = object<Omit<Integration, "fields">>({
  id: text,
  title: text,
  summary: text,
  category: text,
  licence: text,
  setup: text,
  adds: list(text),
  enabled: flag,
  state,
  detail: text,
  checked_at: nullable(text),
  revision: number,
  settings,
  env: list(object({ name: text, label: text, required: flag, set: flag })),
  processes: list(
    object({
      process: oneOf(["api", "worker", "market"] as const),
      state,
      detail: text,
      checked_at: nullable(text),
    }),
  ),
  updated_by: nullable(text),
  updated_at: nullable(text),
});

export const integration: Decode<Integration> = (given, path) => ({
  ...shape(given, path),
  fields: fields(record(given, path)["settings_schema"], `${path}.settings_schema`),
});
export const integrationList = object({ integrations: list(integration) });

export const testResult = object<IntegrationTestResult>({ ok: flag, detail: text });
