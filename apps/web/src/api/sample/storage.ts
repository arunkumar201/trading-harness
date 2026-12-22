/** Private windows and strict settings can make even reading `localStorage` throw. */
export function browserStorage(): Storage | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/** One JSON value in browser storage. Anything missing, broken or from another version reads as null. */
export class JsonStore<T> {
  private readonly storage: Storage | null;
  private readonly key: string;
  private readonly version: number;
  private readonly isValid: (value: unknown) => value is T;

  constructor(
    storage: Storage | null,
    key: string,
    version: number,
    isValid: (value: unknown) => value is T,
  ) {
    this.storage = storage;
    this.key = key;
    this.version = version;
    this.isValid = isValid;
  }

  load(): T | null {
    try {
      const saved: unknown = JSON.parse(this.storage?.getItem(this.key) ?? "null");
      if (!isRecord(saved) || saved["version"] !== this.version) return null;
      return this.isValid(saved["value"]) ? saved["value"] : null;
    } catch {
      return null;
    }
  }

  /** A full or blocked storage loses the copy for the next visit, never the work of this one. */
  save(value: T): void {
    try {
      this.storage?.setItem(this.key, JSON.stringify({ version: this.version, value }));
    } catch {
      return;
    }
  }
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
