import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { Session } from "@/api/types";
import { useChatStore } from "@/features/chat/store";
import { fakeApi, makeAccount, SAMPLE_META } from "@/test/render";
import { nextPlace } from "@/lib/route";
import { closePalette } from "@/workspace/palette-store";
import { usePreferences } from "@/workspace/preferences";

import { App } from "./app";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

beforeEach(() => {
  history.replaceState(null, "", "/");
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  closePalette();
  history.replaceState(null, "", "/");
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

it("shows the landing page to signed-out visitors at / and routes /workspace to sign-in", async () => {
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce(LOCKED)
    .mockResolvedValue({ required: true, authenticated: true, role: "trader", name: "asha" });
  const user = open({ getSession, signIn: async () => {} });
  expect(await screen.findByRole("heading", { name: /Test a trade idea/i })).toBeVisible();
  const signInLink = screen.getAllByRole("link", { name: "Sign in" })[0];
  expect(signInLink).toBeDefined();
  if (signInLink) await user.click(signInLink);
  expect(await password()).toBeVisible();
  expect(window.location.pathname).toBe("/sign-in");
});

it("asks for the password first at /workspace, and for nothing from the backend until then", async () => {
  history.replaceState(null, "", "/workspace");
  const getAccount = vi.fn(async () => makeAccount());
  const signIn = vi.fn(async () => {});
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce(LOCKED)
    .mockResolvedValue({ required: true, authenticated: true, role: "viewer", name: null });
  const user = open({ getSession, getAccount, signIn });
  const field = await password();
  expect(getAccount).not.toHaveBeenCalled();
  await user.type(field, "secret{Enter}");
  expect(signIn).toHaveBeenCalledExactlyOnceWith("secret");
  expect(await workspace()).toBeVisible();
  await waitFor(() => expect(getSession).toHaveBeenCalledTimes(2));
  expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("secret");
});

it("opens for the role of whoever signed in", async () => {
  history.replaceState(null, "", "/workspace");
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce(LOCKED)
    .mockResolvedValue({ required: true, authenticated: true, role: "viewer", name: "asha" });
  const user = open({ getSession, signIn: async () => {} });
  await user.type(await password(), "secret{Enter}");
  expect(await workspace()).toHaveTextContent("Signed in as asha, viewer");
  const stop = await screen.findByRole("button", { name: "Stop trading" });
  expect(stop).toHaveAccessibleDescription(/Stopping trading needs a trader/);
});

it("asks for the role again when a change is refused for lack of rights", async () => {
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce({ required: true, authenticated: true, role: "trader", name: "asha" })
    .mockResolvedValue({ required: true, authenticated: true, role: "viewer", name: "asha" });
  const user = open({
    getSession,
    setKillSwitch: () => Promise.reject(new ApiError("forbidden", "It needs trader.", 403)),
  });
  await user.click(await screen.findByRole("button", { name: "Stop trading" }));
  await waitFor(() => expect(getSession).toHaveBeenCalledTimes(2));
  expect(await screen.findByRole("alert")).toHaveTextContent("It needs trader.");
});

it("goes back to the sign-in when the session has run out", async () => {
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce({ required: true, authenticated: true, role: "admin", name: null })
    .mockResolvedValue(LOCKED);
  open({ getSession, getAccount: refused });
  await password();
  expect(screen.getByLabelText("Name")).toHaveFocus();
  expect(screen.getByText(/Your session ended/)).toBeVisible();
});

it("clears the last person's chat from the screen when someone signs in after a session ran out", async () => {
  history.replaceState(null, "", "/workspace");
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce(LOCKED)
    .mockResolvedValue({ required: true, authenticated: true, role: "trader", name: "ravi" });
  useChatStore.setState({
    conversationId: "of-asha",
    draft: "half a question",
    messages: [
      {
        id: "m1",
        role: "user",
        content: "My secret plan",
        tools: [],
        state: "done",
        error: null,
        mayHaveTraded: false,
      },
    ],
  });
  const user = open({ getSession, signIn: async () => {} });
  await user.type(await password(), "secret{Enter}");
  expect(await workspace()).toBeVisible();
  expect(useChatStore.getState()).toMatchObject({ conversationId: null, draft: "", messages: [] });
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

it("says that an unknown address is no page, and leads to the workspace", async () => {
  history.replaceState(null, "", "/portfolo");
  const user = open({ getSession: async () => OPEN });
  expect(await screen.findByRole("heading", { name: "There is no such page" })).toBeVisible();
  expect(screen.queryByText("Chart")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Workspace" }));
  await waitFor(() => expect(location.pathname).toBe("/workspace"));
});

it("signs out from the palette", async () => {
  const signOut = vi.fn(async () => {});
  const user = open({
    getSession: async () => ({ required: true, authenticated: true, role: "admin", name: null }),
    signOut,
  });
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

it("goes to the page that was asked for after a sign-in, and never to another site", async () => {
  for (const [from, to] of [
    ["/sign-in?next=%2Faccount%2Froles", "/account/roles"],
    ["/sign-in?next=%2F%2Fevil.example", "/"],
    ["/sign-in?next=https%3A%2F%2Fevil.example", "/"],
    ["/sign-in?next=%2F%5Cevil.example", "/"],
    ["/sign-in?next=%2Fsign-in", "/"],
  ]) {
    history.replaceState(null, "", from);
    expect(nextPlace()).toBe(to);
  }
  history.replaceState(null, "", "/account/roles");
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce(LOCKED)
    .mockResolvedValue({ required: true, authenticated: true, role: "trader", name: "asha" });
  const user = open({ getSession, signIn: async () => {}, listPermissions: async () => [] });
  await user.type(await password(), "secret{Enter}");
  expect(await screen.findByRole("heading", { name: "What each role can do" })).toHaveFocus();
  expect(location.pathname).toBe("/account/roles");
});

it("opens nothing until a temporary password is changed", async () => {
  const getAccount = vi.fn(async () => makeAccount());
  const changePassword = vi.fn(async () => {});
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce({
      required: true,
      authenticated: true,
      role: null,
      name: "asha",
      next: "change_password",
    })
    .mockResolvedValue({ required: true, authenticated: true, role: "trader", name: "asha" });
  const user = open({ getSession, getAccount, changePassword });
  expect(await screen.findByRole("heading", { name: "Choose your own password" })).toBeVisible();
  expect(getAccount).not.toHaveBeenCalled();
  await user.type(screen.getByLabelText("Temporary password"), "given to me");
  await user.type(screen.getByLabelText("New password"), "four quiet green lamps");
  await user.type(screen.getByLabelText("New password again"), "four quiet green lamp{Enter}");
  expect(screen.getByRole("alert")).toHaveTextContent("differ");
  await user.type(screen.getByLabelText("New password again"), "s{Enter}");
  expect(changePassword).toHaveBeenCalledExactlyOnceWith("given to me", "four quiet green lamps");
  expect(await workspace()).toBeVisible();
});

it("asks to make the first admin once, and signs them in", async () => {
  const session: Session = { required: false, authenticated: true, role: "admin", setup: "open" };
  const getSession = vi.fn<HarnessApi["getSession"]>().mockResolvedValue(session);
  const addUser = vi.fn<HarnessApi["addUser"]>().mockResolvedValue({
    name: "asha",
    role: "admin",
    created_at: "2026-12-01T00:00:00Z",
  });
  const signIn = vi.fn<HarnessApi["signIn"]>().mockImplementation(async () => {
    getSession.mockResolvedValue({
      required: true,
      authenticated: true,
      role: "admin",
      name: "asha",
    });
  });
  const user = open({ getSession, addUser, signIn });
  await user.type(await screen.findByLabelText("Name"), "Asha");
  await user.type(screen.getByLabelText("Password"), "four quiet green lamps");
  await user.type(screen.getByLabelText("Password again"), "four quiet green lamps{Enter}");
  expect(addUser).toHaveBeenCalledExactlyOnceWith({
    name: "asha",
    role: "admin",
    password: "four quiet green lamps",
    temporary: false,
  });
  expect(await workspace()).toHaveTextContent("Signed in as asha, admin");
});

it("says what to do on a computer that can't set it up", async () => {
  open({ getSession: async () => ({ required: false, authenticated: false, setup: "closed" }) });
  expect(await screen.findByRole("heading", { name: /isn’t set up yet/ })).toBeVisible();
});

it("opens the address that was asked for after the sign-in, and never puts the password in it", async () => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  const asked = "/?symbol=TCS&dock=news&news=announcements&screen_text=tata";
  window.history.replaceState(null, "", asked);
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce(LOCKED)
    .mockResolvedValue({ required: true, authenticated: true, role: "trader", name: "ravi" });
  const instrument = {
    symbol: "TCS",
    name: "Tata Consultancy",
    sector: "IT",
    exchange: "NSE",
    isin: null,
  };
  const user = open({
    getSession,
    signIn: async () => {},
    listInstruments: async () => ({ instruments: [instrument], meta: SAMPLE_META }),
  });
  const field = await password();
  expect(window.location.pathname).toBe("/sign-in");
  expect(nextPlace()).toBe(asked);
  await user.type(field, "secret{Enter}");
  expect(await workspace()).toBeVisible();
  await waitFor(() => expect(usePreferences.getState().symbol).toBe("TCS"));
  await waitFor(() => expect(window.location.search).toContain("interval=1d"));
  expect(Object.fromEntries(new URLSearchParams(window.location.search))).toMatchObject({
    symbol: "TCS",
    dock: "news",
    news: "announcements",
    screen_text: "tata",
  });
  expect(window.location.href).not.toContain("secret");
});

it("shows the public pages without a sign-in, and a 404 for an address no screen has", async () => {
  history.replaceState(null, "", "/pricing");
  open({ getSession: async () => LOCKED });
  expect(await screen.findByRole("heading", { level: 1, name: /pric|plan/i })).toBeVisible();
  cleanup();
  history.replaceState(null, "", "/no-such-page");
  open({ getSession: async () => LOCKED });
  expect(await screen.findByRole("heading", { level: 1 })).toBeVisible();
  expect(window.location.pathname).toBe("/no-such-page");
});
