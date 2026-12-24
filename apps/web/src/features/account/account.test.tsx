import { focusManager } from "@tanstack/react-query";
import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { OwnAccount, OwnSession } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { AccountScreen } from ".";
import { agentWords } from "./agent-words";

afterEach(() => history.replaceState(null, "", "/"));

const ASHA: OwnAccount = {
  kind: "user",
  name: "asha",
  email: null,
  role: "trader",
  created_at: "2026-12-01T00:00:00Z",
  password_set_at: "2026-12-01T00:00:00Z",
  two_step: false,
  two_step_required: false,
  recovery_codes_left: 0,
};
const HERE: OwnSession = {
  id: "a".repeat(16),
  created_at: "2026-12-23T04:00:00Z",
  last_seen_at: "2026-12-23T05:00:00Z",
  ends_at: "2026-12-23T06:00:00Z",
  client: "10.0.0.7",
  agent: "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/150.0.0.0 Safari/537.36",
  current: true,
};
const PHONE: OwnSession = {
  ...HERE,
  id: "b".repeat(16),
  agent: "Mozilla/5.0 (iPhone; CPU iPhone OS 20_0 like Mac OS X) Version/20.0 Safari/604.1",
  current: false,
};

const listPermissions = async () => [
  {
    key: "users.manage",
    area: "Administration",
    label: "Add people",
    roles: ["admin" as const],
    recent_login: true,
  },
];

const show = (path: string, methods: Partial<HarnessApi> = {}) =>
  renderPanel(<AccountScreen path={path} />, { ...signedInAs("trader"), ...methods });
const button = (name: string | RegExp) => screen.getByRole("button", { name });

it("turns two-step sign-in on, and keeps the secrets nowhere", async () => {
  let account = ASHA;
  const confirmTwoStep = vi
    .fn<HarnessApi["confirmTwoStep"]>()
    .mockRejectedValueOnce(new ApiError("wrong_code", "That code isn't right.", 401))
    .mockImplementation(async () => {
      account = { ...ASHA, two_step: true, recovery_codes_left: 2 };
      return ["AAAA-BBBB-CCCC-DDDD", "EEEE-FFFF-GGGG-HHHH"];
    });
  const getOwnAccount = vi.fn(async () => account);
  const { user } = show("/account", {
    getOwnAccount,
    beginTwoStep: async () => ({ secret: "ABCDEFGH", uri: "otpauth://totp/x?secret=ABCDEFGH" }),
    confirmTwoStep,
  });
  await user.click(await screen.findByRole("button", { name: "Set up two-step sign-in" }));
  expect(await screen.findByRole("img", { name: /QR code/ })).toBeVisible();
  expect(screen.getByText("ABCD EFGH")).toBeVisible();
  await user.type(screen.getByLabelText("Code from the app"), "000000");
  expect(await screen.findByRole("alert")).toHaveTextContent("isn't right");
  await user.type(screen.getByLabelText("Code from the app"), "123456");
  expect(await screen.findByText("AAAA-BBBB-CCCC-DDDD")).toBeVisible();
  expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toMatch(/AAAA|ABCD/);
  // Back from a password manager. The account is asked for again, and the codes must stay.
  const asked = getOwnAccount.mock.calls.length;
  act(() => focusManager.setFocused(false));
  act(() => focusManager.setFocused(true));
  await waitFor(() => expect(getOwnAccount.mock.calls.length).toBeGreaterThan(asked));
  act(() => focusManager.setFocused(undefined));
  expect(screen.getByText("AAAA-BBBB-CCCC-DDDD")).toBeVisible();
  await user.click(button("I saved them"));
  expect(await screen.findByText(/2 of 10 recovery codes are left\. Make new ones/)).toBeVisible();
  expect(screen.queryByText("AAAA-BBBB-CCCC-DDDD")).toBeNull();
});

it("turns two-step sign-in off only after a second press", async () => {
  const endTwoStep = vi.fn(async () => {});
  const on = { ...ASHA, two_step: true, recovery_codes_left: 9 };
  const { user } = show("/account", { getOwnAccount: async () => on, endTwoStep });
  await user.click(await screen.findByRole("button", { name: "Turn off" }));
  expect(endTwoStep).not.toHaveBeenCalled();
  await user.click(button("Yes, turn it off"));
  expect(endTwoStep).toHaveBeenCalledOnce();
});

it("changes the password and says that the other sessions ended", async () => {
  const changePassword = vi
    .fn<HarnessApi["changePassword"]>()
    .mockRejectedValueOnce(
      new ApiError("wrong_password", "Your current password isn't right.", 401),
    )
    .mockResolvedValue();
  const { user } = show("/account", { getOwnAccount: async () => ASHA, changePassword });
  await user.click(await screen.findByRole("button", { name: "Change password" }));
  const current = screen.getByLabelText("Current password");
  expect(current).toHaveFocus();
  await user.type(current, "wrong");
  await user.type(screen.getByLabelText("New password"), "short");
  await user.click(button("Change password"));
  expect(screen.getByLabelText("New password")).toHaveAccessibleDescription(/at least 12/);
  await user.type(screen.getByLabelText("New password"), " but longer now");
  await user.type(screen.getByLabelText("New password again"), "short but longer now{Enter}");
  expect(await screen.findByRole("alert")).toHaveTextContent("current password isn't right");
  expect(current).toHaveValue("");
  await user.type(current, "right{Enter}");
  expect(changePassword).toHaveBeenLastCalledWith("right", "short but longer now");
  expect(await screen.findByText(/Your password was changed/)).toBeVisible();
});

it("lists where the person is signed in and ends one or all others", async () => {
  let sessions = [HERE, PHONE, { ...PHONE, id: "c".repeat(16), client: "10.0.0.8" }];
  const endSession = vi.fn(async (id: string) => {
    sessions = sessions.filter((one) => one.id !== id);
  });
  const endOtherSessions = vi.fn(async () => {
    sessions = [HERE];
    return 1;
  });
  const { user } = show("/account/sessions", {
    listOwnSessions: async () => sessions,
    endSession,
    endOtherSessions,
  });
  expect(await screen.findByText("This one and 2 more.")).toBeVisible();
  expect(screen.getByText("Chrome on Linux")).toBeVisible();
  await user.click(button("Sign out Safari on iOS, 10.0.0.7"));
  expect(endSession).toHaveBeenCalledExactlyOnceWith("b".repeat(16));
  expect(await screen.findByText("Safari on iOS was signed out.")).toHaveFocus();
  await user.click(button("Sign out everywhere else"));
  expect(await screen.findByText("One other session ended.")).toBeVisible();
  await waitFor(() => expect(button("Sign out everywhere else")).toBeDisabled());
});

it("shows what each role can do, and why a trader can't manage people", async () => {
  const roles = show("/account/roles", { listPermissions });
  expect(await screen.findByRole("row", { name: "Add people * no no yes" })).toBeVisible();
  roles.unmount();
  show("/account/users");
  expect(await screen.findByText(/Managing users needs an admin/)).toBeVisible();
});

it("explains the owner password, which can't be changed here", async () => {
  const owner = { ...ASHA, kind: "owner" as const, name: null, role: "admin" as const };
  show("/account", { getOwnAccount: async () => owner });
  expect(await screen.findByText("You are using the owner password")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Change password" })).toBeNull();
});

it.each([
  [null, "Unknown browser"],
  ["curl/9.0", "Unknown browser"],
  ["Mozilla/5.0 (Windows NT 10.0) Chrome/150 Safari/537 Edg/150", "Edge on Windows"],
  ["Mozilla/5.0 (Macintosh; Intel Mac OS X 15) Version/20 Safari/605", "Safari on macOS"],
  ["Mozilla/5.0 (Linux; Android 16) Chrome/150 Mobile Safari/537", "Chrome on Android"],
])("reads %s", (agent, words) => expect(agentWords(agent)).toBe(words));

it("closes the account only after the person's own name, and not for the owner", async () => {
  const closeAccount = vi.fn(async () => {
    throw new ApiError("conflict", "A run of yours is still at work.", 409);
  });
  const { user } = show("/account/data", { getOwnAccount: async () => ASHA, closeAccount });
  await user.click(await screen.findByRole("button", { name: "Close my account" }));
  await user.type(screen.getByLabelText(/^Type your name/), "ash");
  expect(button("Close my account for good")).toBeDisabled();
  await user.type(screen.getByLabelText(/^Type your name/), "a");
  await user.click(button("Close my account for good"));
  expect(closeAccount).toHaveBeenCalledExactlyOnceWith("asha");
  expect(await screen.findByRole("alert")).toHaveTextContent("still at work");
});

it("offers the owner no account to close", async () => {
  show("/account/data", { getOwnAccount: async () => ({ ...ASHA, kind: "owner", name: null }) });
  expect(await screen.findByText(/there is none to close/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Close my account" })).toBeNull();
});

it("keeps the data of the workspace for admins", async () => {
  show("/account/export");
  expect(await screen.findByText("For admins only")).toBeVisible();
});
