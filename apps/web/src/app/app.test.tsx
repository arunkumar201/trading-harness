import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { Session } from "@/api/types";
import { fakeApi, makeAccount, SAMPLE_META } from "@/test/render";
import { closePalette } from "@/workspace/palette-store";

import { App } from "./app";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

afterEach(() => {
  vi.useRealTimers();
  closePalette();
});

const OPEN: Session = { required: false, authenticated: false };
const LOCKED: Session = { required: true, authenticated: false };
const refused = async () => {
  throw new ApiError("unauthorized", "Sign in to continue.", 401);
};

function open(methods: Partial<HarnessApi>) {
  render(<App api={fakeApi({ kind: "api", getAccount: async () => makeAccount(), ...methods })} />);
  return userEvent.setup();
}

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const workspace = () => screen.findByRole("banner");
const password = () => screen.findByLabelText("Password");

it("opens the workspace when no sign-in is needed", async () => {
  open({ getSession: async () => OPEN });
  expect(await workspace()).toBeVisible();
  expect(screen.queryByLabelText("Password")).toBeNull();
});

it("asks for the password first, and for nothing from the backend until then", async () => {
  const getAccount = vi.fn(async () => makeAccount());
  const signIn = vi.fn(async () => {});
  const user = open({ getSession: async () => LOCKED, getAccount, signIn });
  const field = await password();
  expect(getAccount).not.toHaveBeenCalled();
  await user.type(field, "secret{Enter}");
  expect(signIn).toHaveBeenCalledExactlyOnceWith("secret");
  expect(await workspace()).toBeVisible();
  expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("secret");
});

it("goes back to the sign-in when the session has run out", async () => {
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce({ required: true, authenticated: true })
    .mockResolvedValue(LOCKED);
  open({ getSession, getAccount: refused });
  expect(await password()).toHaveFocus();
});

it("shows no sign-in for a refusal that a password can't fix", async () => {
  const getSession = vi.fn(async () => OPEN);
  open({ getSession, getAccount: refused });
  expect(await workspace()).toBeVisible();
  await waitFor(() => expect(getSession.mock.calls.length).toBeGreaterThan(1));
  expect(screen.queryByLabelText("Password")).toBeNull();
});

it("opens the workspace when the backend does not answer", async () => {
  open({ getSession: () => Promise.reject(new ApiError("unreachable", "No answer.")) });
  expect(await workspace()).toBeVisible();
});

it("signs out from the palette", async () => {
  const signOut = vi.fn(async () => {});
  const user = open({ getSession: async () => ({ required: true, authenticated: true }), signOut });
  await workspace();
  await user.keyboard("{Control>}k{/Control}Sign out{Enter}");
  expect(await password()).toBeVisible();
  expect(signOut).toHaveBeenCalledOnce();
});

it("leaves no palette open behind the sign-in when a session runs out", async () => {
  let over = false;
  const user = open({
    getSession: async () => ({ required: true, authenticated: !over }),
    getAccount: async () => (over ? refused() : makeAccount()),
    signIn: async () => {
      over = false;
    },
  });
  await workspace();
  await user.keyboard("{Control>}k{/Control}");
  expect(screen.getByRole("dialog", { name: "Search or run" })).toBeVisible();
  over = true;
  await user.type(await screen.findByLabelText("Password", {}, { timeout: 8000 }), "secret{Enter}");
  expect(await workspace()).toBeVisible();
  expect(screen.queryByRole("dialog")).toBeNull();
}, 15_000);

it("loads what failed during an outage once the backend answers again", async () => {
  vi.useFakeTimers();
  let down = true;
  const answer = <T,>(value: T) =>
    vi.fn(async () => {
      if (down) throw new ApiError("unreachable", "No answer.");
      return value;
    });
  const listInstruments = answer({ instruments: [], meta: SAMPLE_META });
  open({ getSession: answer(OPEN), getAccount: answer(makeAccount()), listInstruments });
  await wait(20_000);
  const tries = listInstruments.mock.calls.length;
  await wait(20_000);
  expect(listInstruments).toHaveBeenCalledTimes(tries);
  down = false;
  // Only the account is asked for again and again.
  await wait(10_000);
  expect(listInstruments).toHaveBeenCalledTimes(tries + 1);
  await wait(20_000);
  expect(listInstruments).toHaveBeenCalledTimes(tries + 1);
});
