/**
 * Small checks for JSON from the backend. A decoder returns the value in the type the workspace
 * uses, or throws a ShapeError that names the field. Fields nobody asked for are left out.
 */

import type { Money } from "../types";

export type Decode<T> = (value: unknown, path: string) => T;

export class ShapeError extends Error {
  readonly path: string;

  constructor(path: string) {
    super(`Unexpected value at ${path || "the top level"}`);
    this.name = "ShapeError";
    this.path = path;
  }
}

type JsonObject = Record<string, unknown>;

const isObject = (value: unknown): value is JsonObject =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const join = (path: string, key: string): string => (path ? `${path}.${key}` : key);

export const text: Decode<string> = (value, path) => {
  if (typeof value !== "string") throw new ShapeError(path);
  return value;
};

export const number: Decode<number> = (value, path) => {
  if (typeof value !== "number" || !Number.isFinite(value)) throw new ShapeError(path);
  return value;
};

/** Money and prices: decimal text, kept as text so that no digit is lost. */
export const money: Decode<Money> = (value, path) => {
  if (typeof value !== "string" || !/^-?\d+(\.\d+)?$/.test(value)) throw new ShapeError(path);
  return value;
};

export const flag: Decode<boolean> = (value, path) => {
  if (typeof value !== "boolean") throw new ShapeError(path);
  return value;
};

export const record: Decode<JsonObject> = (value, path) => {
  if (!isObject(value)) throw new ShapeError(path);
  return value;
};

export function list<T>(item: Decode<T>): Decode<T[]> {
  return (value, path) => {
    if (!Array.isArray(value)) throw new ShapeError(path);
    return value.map((entry, i) => item(entry, `${path}[${i}]`));
  };
}

/** A missing field counts as null. */
export function nullable<T>(inner: Decode<T>): Decode<T | null> {
  return (value, path) => (value === null || value === undefined ? null : inner(value, path));
}

/** For fields that older answers may lack. A wrong type is still an error. */
export function withDefault<T>(inner: Decode<T>, missing: T): Decode<T> {
  return (value, path) => (value === undefined ? missing : inner(value, path));
}

/** With `other`, a value this version doesn't know yet becomes `other`. */
export function oneOf<const T extends string>(allowed: readonly T[], other?: T): Decode<T> {
  return (value, path) => {
    const known = allowed.find((entry) => entry === value);
    if (known !== undefined) return known;
    if (other !== undefined && typeof value === "string") return other;
    throw new ShapeError(path);
  };
}

export function object<T extends object>(fields: { [K in keyof T]-?: Decode<T[K]> }): Decode<T> {
  const entries = Object.entries(fields) as [string, Decode<unknown>][];
  return (value, path) => {
    const source = record(value, path);
    const out: JsonObject = {};
    for (const [key, decode] of entries) out[key] = decode(source[key], join(path, key));
    return out as T;
  };
}

const CALENDAR_DAY = /^\d{4}-\d{2}-\d{2}$/;
const INSTANT = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}.*(?:Z|[+-]\d{2}:?\d{2})$/i;

/** YYYY-MM-DD to midnight UTC of that day, in Unix ms. */
export const calendarDay: Decode<number> = (value, path) => {
  const time = typeof value === "string" && CALENDAR_DAY.test(value) ? Date.parse(value) : NaN;
  if (Number.isNaN(time)) throw new ShapeError(path);
  return time;
};

/** An ISO time to Unix ms. Without an offset it would be read in the viewer's own zone, so refuse it. */
export const isoInstant: Decode<number> = (value, path) => {
  const time = typeof value === "string" && INSTANT.test(value) ? Date.parse(value) : NaN;
  if (Number.isNaN(time)) throw new ShapeError(path);
  return time;
};

/** An object whose names nobody knows beforehand, such as sizes by the name of a section. */
export function map<T>(inner: Decode<T>): Decode<Record<string, T>> {
  return (value, path) =>
    Object.fromEntries(
      Object.entries(record(value, path)).map(([key, entry]) => [
        key,
        inner(entry, join(path, key)),
      ]),
    );
}
