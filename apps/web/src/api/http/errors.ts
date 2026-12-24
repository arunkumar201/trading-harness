import { ApiError } from "../client";
import { ShapeError } from "./decode";

export const abortError = (): DOMException =>
  new DOMException("The call was stopped", "AbortError");

export const unreachable = (status = 0): ApiError =>
  new ApiError(
    "unreachable",
    "The backend isn't answering. Check that it is running, then try again.",
    status,
  );

export const badResponse = (status: number, field?: string): ApiError =>
  new ApiError(
    "bad_response",
    field
      ? `The backend sent an answer this app can't read (field ${field}).`
      : "The backend sent an answer this app can't read.",
    status,
  );

/** A write that timed out may still have happened, and the message must not suggest otherwise. */
export const timedOut = (isWrite: boolean): ApiError =>
  new ApiError(
    "timeout",
    isWrite
      ? "The backend took too long to answer. This may still have gone through, so check before you try again."
      : "The backend took too long to answer. Try again.",
  );

export const isStatus = (error: unknown, status: number): boolean =>
  error instanceof ApiError && error.status === status;

export function parseJson(body: string, status: number): unknown {
  try {
    return JSON.parse(body) as unknown;
  } catch {
    throw badResponse(status);
  }
}

/** Runs a decoder and turns a wrong shape into an ApiError. */
export function decoded<T>(run: () => T, status: number): T {
  try {
    return run();
  } catch (error) {
    if (error instanceof ShapeError) throw badResponse(status, error.path || undefined);
    throw error;
  }
}

function envelope(body: string): { code: string; message: string } | null {
  try {
    const { error } = JSON.parse(body) as { error?: { code?: unknown; message?: unknown } };
    const { code, message } = error ?? {};
    return typeof code === "string" && typeof message === "string" && message
      ? { code, message }
      : null;
  } catch {
    return null;
  }
}

/** The ApiError for an answer with an error status. */
export function fromFailure(status: number, body: string): ApiError {
  const sent = envelope(body);
  // What was typed is wrong, which says nothing about the session.
  if (status === 401 && sent && (sent.code === "wrong_password" || sent.code === "wrong_code")) {
    return new ApiError(sent.code, sent.message, status);
  }
  if (status === 401) {
    return new ApiError("unauthorized", sent?.message ?? "Sign in to continue.", status);
  }
  if (sent) return new ApiError(sent.code, sent.message, status);
  // Proxies answer these when nothing is behind them. Vite's proxy uses an empty 500.
  if ([502, 503, 504].includes(status) || (status === 500 && !body.trim())) {
    return unreachable(status);
  }
  if (status === 404) {
    return new ApiError("not_found", "The backend doesn't have what was asked for.", status);
  }
  if (status === 429) {
    return new ApiError("rate_limited", "Too many requests. Wait a moment and try again.", status);
  }
  if (status < 500) {
    return new ApiError("rejected", `The backend refused this request (${status}).`, status);
  }
  return new ApiError("server_error", `The backend ran into a problem (${status}).`, status);
}
