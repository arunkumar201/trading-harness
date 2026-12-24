import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import { renderPanel } from "@/test/render";

import { SessionGuard } from "./session-guard";

afterEach(() => vi.useRealTimers());

const MINUTE = 60_000;
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

/** A backend that ends a session after an hour without use. `used` is the last use it knows of. */
function setup() {
  vi.useFakeTimers();
  const state = { used: Date.now() };
  const end = Date.now() + 12 * 60 * MINUTE;
  const getSession = vi.fn<HarnessApi["getSession"]>(async () => ({
    required: true,
    authenticated: true,
    role: "trader",
    name: "asha",
    seconds_left: Math.round((end - Date.now()) / 1000),
    idle_seconds_left: Math.max(0, Math.round((state.used + 60 * MINUTE - Date.now()) / 1000)),
  }));
  const signOut = vi.fn(async () => {});
  renderPanel(<SessionGuard />, { getSession, signOut });
  return { state, getSession, signOut };
}

it("warns a minute before the end, and stays when asked to", async () => {
  const { state } = setup();
  await wait(58 * MINUTE);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  await wait(1.5 * MINUTE);
  expect(screen.getByRole("alertdialog", { name: "Still there?" })).toHaveTextContent(
    /3[01] seconds/,
  );
  // The press counts as use, so the backend moves the end.
  state.used = Date.now();
  fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
  await wait(2000);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  await wait(59 * MINUTE);
  expect(screen.getByRole("alertdialog")).toBeVisible();
});

it("says nothing when the person was busy here or in another tab", async () => {
  const { state, getSession } = setup();
  await wait(50 * MINUTE);
  state.used = Date.now();
  const asked = getSession.mock.calls.length;
  await wait(20 * MINUTE);
  expect(getSession.mock.calls.length).toBe(asked + 1);
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

it("asks the backend again once the time is up", async () => {
  const { getSession } = setup();
  await wait(59.5 * MINUTE);
  const asked = getSession.mock.calls.length;
  await wait(MINUTE);
  const more = getSession.mock.calls.length - asked;
  // Not nonstop either, when the backend still says that the session is open.
  expect(more).toBeGreaterThan(0);
  expect(more).toBeLessThan(30);
});
