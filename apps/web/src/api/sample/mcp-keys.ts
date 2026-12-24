import { ApiError } from "../client";
import type { McpKey, McpKeys, NewMcpKey } from "../types";
import { newId } from "./ids";
import { isRecord, JsonStore } from "./storage";

const PATH = "/api/v1/mcp";
const MOST_KEYS = 10;
const LIFE_MS = 90 * 86_400_000;

const areKeys = (value: unknown): value is McpKey[] =>
  Array.isArray(value) &&
  value.every(
    (item) =>
      isRecord(item) &&
      ["id", "name", "created_at", "expires_at"].every((field) => typeof item[field] === "string"),
  );

/** Shows how a key is made. No server is behind the sample, so these open nothing. */
export class SampleMcpKeys {
  private readonly store: JsonStore<McpKey[]>;
  private readonly now: () => number;
  private keys: McpKey[];

  constructor(storage: Storage | null, now: () => number) {
    this.now = now;
    this.store = new JsonStore(storage, "harness.sample.mcp-keys", 1, areKeys);
    this.keys = this.store.load() ?? [];
  }

  list(): McpKeys {
    return { path: PATH, keys: structuredClone(this.keys) };
  }

  create(name: string): NewMcpKey {
    const now = this.now();
    if (this.keys.filter((key) => Date.parse(key.expires_at) > now).length >= MOST_KEYS) {
      throw new ApiError("conflict", `Remove a key first. ${MOST_KEYS} is the most.`, 409);
    }
    const key: McpKey = {
      id: newId("key"),
      name,
      created_at: new Date(now).toISOString(),
      expires_at: new Date(now + LIFE_MS).toISOString(),
      last_used_at: null,
    };
    this.set([...this.keys, key]);
    return { ...key, path: PATH, key: newId("sample-key") };
  }

  remove(id: string): McpKeys {
    const left = this.keys.filter((key) => key.id !== id);
    if (left.length === this.keys.length) {
      throw new ApiError("not_found", "There is no key by that id.", 404);
    }
    this.set(left);
    return this.list();
  }

  private set(keys: McpKey[]): void {
    this.keys = keys;
    this.store.save(keys);
  }
}
