import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { Session } from "@/api/types";
import { fakeApi, makeAccount } from "@/test/render";

import { App } from "./app";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

const OPEN: Session = { required: false, authenticated: false, role: null, name: null };
const LOCKED: Session = { required: true, authenticated: false, role: null, name: null };
const OWNER: Session = { required: true, authenticated: true, role: "admin", name: null };
const VIEWER: Session = { required: true, authenticated: true, role: "viewer", name: "asha" };
const refused = async () => {
  throw new ApiError("unauthorized", "Sign in to continue.", 401);
};
const forbidden = async () => {
  throw new ApiError("forbidden", "Your login can't do this.", 403);
};

function open(methods: Partial<HarnessApi>) {
  render(<App api={fakeApi({ kind: "api", getAccount: async () => makeAccount(), ...methods })} />);
  return userEvent.setup();
}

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
  const getSession = vi.fn(async () => (signIn.mock.calls.length ? OWNER : LOCKED));
  const user = open({ getSession, getAccount, signIn });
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
    .mockResolvedValueOnce(OWNER)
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
  const user = open({ getSession: async () => OWNER, signOut });
  await workspace();
  await user.keyboard("{Control>}k{/Control}Sign out{Enter}");
  expect(await password()).toBeVisible();
  expect(signOut).toHaveBeenCalledOnce();
});

it("says who is signed in, and offers a viewer nothing that would be refused", async () => {
  const signIn = vi.fn(async () => {});
  const getSession = vi.fn(async () => (signIn.mock.calls.length ? VIEWER : LOCKED));
  const user = open({ getSession, signIn });
  await user.type(await screen.findByLabelText("Name"), "asha");
  await user.type(await password(), "secret{Enter}");
  const banner = await workspace();
  expect(within(banner).getByText(/asha, viewer/)).toBeInTheDocument();
  expect(await within(banner).findByRole("region", { name: "Paper account" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Stop trading" })).toBeNull();
  await user.keyboard("{Control>}k{/Control}");
  await screen.findByRole("option", { name: "Sign out" });
  expect(screen.queryByRole("option", { name: /^(Buy|Sell) / })).toBeNull();
  await user.keyboard("{Escape}");
});

it("notices a role that was taken away while the page was open", async () => {
  const trader: Session = { ...VIEWER, role: "trader" };
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce(trader)
    .mockResolvedValue(VIEWER);
  const user = open({ getSession, setKillSwitch: forbidden });
  await user.click(await screen.findByRole("button", { name: "Stop trading" }));
  const dialog = await screen.findByRole("alertdialog");
  await user.click(within(dialog).getByRole("button", { name: "Stop trading" }));
  expect(await screen.findByText(/asha, viewer/)).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Stop trading" })).toBeNull());
});
