import { isIdle } from "@/lib/activity";

import { ApiError } from "../client";
import type { Decode } from "./decode";
import {
  abortError,
  badResponse,
  decoded,
  fromFailure,
  isStatus,
  parseJson,
  timedOut,
  unreachable,
} from "./errors";

export const DEFAULT_TIMEOUT_MS = 20_000;

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal | undefined;
  timeoutMs?: number;
}

type Fetch = typeof fetch;

/** Every request goes through here: same-origin cookies, timeouts and one way of failing. */
export class Transport {
  private readonly baseUrl: string;
  private readonly fetch: Fetch;
  /** Parts of the contract this backend doesn't have yet. Kept until the page is loaded again. */
  private readonly missing = new Set<string>();

  constructor(baseUrl: string, fetchFn: Fetch) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.fetch = fetchFn;
  }

  /** The full address, for an image or a link that the browser fetches by itself. */
  url(path: string): string {
    return this.baseUrl + path;
  }

  async json<T>(path: string, decode: Decode<T>, options: RequestOptions = {}): Promise<T> {
    const { status, body } = await this.text(path, options);
    const data = parseJson(body, status);
    return decoded(() => decode(data, ""), status);
  }

  /** For a call that answers with nothing (null here) or with JSON. */
  async jsonOrNothing<T>(
    path: string,
    decode: Decode<T>,
    options: RequestOptions,
  ): Promise<T | null> {
    const { status, body } = await this.text(path, options);
    return body ? decoded(() => decode(parseJson(body, status), ""), status) : null;
  }

  /** For calls whose answer has nothing to read. */
  async send(path: string, options: RequestOptions): Promise<void> {
    await this.text(path, options);
  }

  /** For an answer that is a file. The backend names it. */
  async file(path: string, options: RequestOptions): Promise<{ name: string; blob: Blob }> {
    return this.answer(path, options, async (response) => ({
      name:
        /filename="([\w.-]+)"/.exec(response.headers.get("content-disposition") ?? "")?.[1] ?? "",
      blob: await response.blob(),
    }));
  }

  /** Opens an event stream. The signal closes it. There is no timeout. */
  async stream(path: string, options: RequestOptions = {}): Promise<ReadableStream<Uint8Array>> {
    const { signal } = options;
    if (signal?.aborted) throw abortError();
    try {
      const response = await this.fetch(
        this.baseUrl + path,
        init(options, signal, "text/event-stream"),
      );
      if (!response.ok) throw fromFailure(response.status, await response.text());
      const type = response.headers.get("content-type") ?? "";
      if (!response.body || !type.toLowerCase().startsWith("text/event-stream")) {
        void response.body?.cancel().catch(() => {});
        throw badResponse(response.status);
      }
      return response.body;
    } catch (error) {
      if (signal?.aborted) throw abortError();
      throw error instanceof ApiError ? error : unreachable();
    }
  }

  /** Null when this backend has no such endpoint. After one 404 it isn't asked again. */
  async optional<T>(name: string, call: () => Promise<T>): Promise<T | null> {
    if (this.missing.has(name)) return null;
    try {
      return await call();
    } catch (error) {
      if (!isStatus(error, 404)) throw error;
      this.missing.add(name);
      return null;
    }
  }

  isMissing(name: string): boolean {
    return this.missing.has(name);
  }

  markMissing(name: string): void {
    this.missing.add(name);
  }

  private text(path: string, options: RequestOptions): Promise<{ status: number; body: string }> {
    return this.answer(path, options, async (response) => ({
      status: response.status,
      body: await response.text(),
    }));
  }

  private async answer<T>(
    path: string,
    options: RequestOptions,
    read: (response: Response) => Promise<T>,
  ): Promise<T> {
    const { signal, timeoutMs = DEFAULT_TIMEOUT_MS, method = "GET" } = options;
    if (signal?.aborted) throw abortError();
    const controller = new AbortController();
    const stop = () => controller.abort();
    signal?.addEventListener("abort", stop, { once: true });
    let late = false;
    const timer = setTimeout(() => {
      late = true;
      stop();
    }, timeoutMs);
    try {
      const response = await this.fetch(
        this.baseUrl + path,
        init(options, controller.signal, "application/json"),
      );
      // Read inside the try, so the timeout also covers a body that stalls.
      const found = response.ok ? await read(response) : await response.text();
      if (signal?.aborted) throw abortError();
      if (!response.ok) throw fromFailure(response.status, found as string);
      return found as T;
    } catch (error) {
      if (signal?.aborted) throw abortError();
      if (error instanceof ApiError) throw error;
      throw late ? timedOut(method !== "GET") : unreachable();
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener("abort", stop);
    }
  }
}

function init(
  { method = "GET", body }: RequestOptions,
  signal: AbortSignal | undefined,
  accept: string,
): RequestInit {
  return {
    method,
    credentials: "include",
    headers: {
      Accept: accept,
      // Screens refresh by themselves. That must not keep an empty desk signed in.
      ...(isIdle() ? { "X-User-Idle": "1" } : {}),
      // A file goes as it is. Everything else is JSON.
      ...(body === undefined
        ? {}
        : {
            "Content-Type": body instanceof Blob ? "application/octet-stream" : "application/json",
          }),
    },
    ...(body === undefined ? {} : { body: body instanceof Blob ? body : JSON.stringify(body) }),
    ...(signal ? { signal } : {}),
  };
}
