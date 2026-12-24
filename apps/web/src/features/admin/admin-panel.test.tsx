import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { LimitSet, User } from "@/api/types";
import { createSampleApi } from "@/api/sample";
import { renderPanel, signedInAs, signedInAsOperator } from "@/test/render";

import { InvitationsSection } from "@/features/invitations";
import { AdminPanel } from ".";

const ASHA: User = { name: "asha", role: "admin", created_at: "2026-12-01T00:00:00Z" };
const RAVI: User = { name: "ravi", role: "viewer", created_at: "2026-12-02T00:00:00Z" };
const USERS = [ASHA, RAVI];
const LIMITS: LimitSet = {
  version: 3,
  max_order_value: "200000.00",
  max_quantity: 100000,
  max_position_pct: 25,
  max_sector_pct: 50,
  max_gross_exposure_pct: 100,
  max_open_positions: 10,
  max_daily_loss: "30000.00",
  max_drawdown_pct: 20,
  price_collar_pct: 10,
  circuit_band_pct: 20,
  tick_size: "0.05",
  max_price_age_sessions: 1,
  max_orders_per_second: 5,
  max_auto_fills_per_strategy: 20,
  instrument_rules: { INFY: { tradable: false, lot_size: 1 } },
};
const PASSWORD = "correct horse battery";
const tooOld = () => new ApiError("fresh_login_required", "Log in again first.", 403);

function setup(methods: Partial<HarnessApi> = {}) {
  return renderPanel(<AdminPanel />, {
    ...signedInAs("admin"),
    listUsers: async () => USERS,
    getLimits: async () => LIMITS,
    ...methods,
  });
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const stored = () => JSON.stringify({ ...localStorage, ...sessionStorage });

it("lists the people who may sign in and marks the one who is", async () => {
  setup();
  expect(await screen.findByRole("row", { name: /asha \(you\) admin/ })).toBeVisible();
  expect(screen.getByRole("row", { name: /ravi viewer/ })).toBeVisible();
});

it("is for admins only", async () => {
  const listUsers = vi.fn(async () => USERS);
  setup({ ...signedInAs("trader"), listUsers });
  expect(await screen.findByText("For admins only")).toBeVisible();
  expect(screen.getByText(/needs an admin\. You are signed in as a trader/)).toBeVisible();
});

const tabs = () => screen.getAllByRole("radio").map((tab) => tab.textContent);

it("shows what is the same for every customer to an operator only", async () => {
  window.history.replaceState(null, "", "/?admin_view=integrations");
  const { unmount } = setup();
  expect(await screen.findByRole("row", { name: /ravi viewer/ })).toBeVisible();
  expect(tabs()).toEqual(["Users and limits", "AI usage"]);
  unmount();
  setup(signedInAsOperator());
  await waitFor(() =>
    expect(tabs()).toEqual([
      "Users and limits",
      "Integrations",
      "Models",
      "AI usage",
      "Platform health",
    ]),
  );
  window.history.replaceState(null, "", "/");
});

it("adds a user, with a password that is kept nowhere", async () => {
  const log = vi.spyOn(console, "log");
  const addUser = vi.fn(async () => RAVI);
  const listUsers = vi.fn(async () => USERS);
  const { user } = setup({ addUser, listUsers });
  await user.click(await screen.findByRole("button", { name: "Add user" }));
  const dialog = within(screen.getByRole("dialog", { name: "Add a user" }));
  const password = dialog.getByLabelText("Password");
  expect(password).toHaveAttribute("type", "password");
  expect(password).toHaveAttribute("autocomplete", "new-password");

  // Said here, before the backend has to.
  await user.type(dialog.getByLabelText("Name"), "me era{Enter}");
  expect(dialog.getByLabelText("Name")).toHaveAccessibleDescription(/letters, digits/);
  await user.clear(dialog.getByLabelText("Name"));
  await user.type(dialog.getByLabelText("Name"), "Meera");
  await user.type(password, "short{Enter}");
  expect(password).toHaveAccessibleDescription("Use at least 12 characters.");
  expect(password).toHaveFocus();
  expect(addUser).not.toHaveBeenCalled();

  await user.click(dialog.getByRole("combobox", { name: "Role" }));
  await user.click(screen.getByRole("option", { name: "trader" }));
  await user.clear(password);
  await user.type(password, `${PASSWORD}{Enter}`);
  expect(addUser).toHaveBeenCalledExactlyOnceWith({
    name: "meera",
    email: null,
    role: "trader",
    password: PASSWORD,
  });
  expect(await screen.findByText("meera was added as trader.")).toBeVisible();
  await waitFor(() => expect(listUsers).toHaveBeenCalledTimes(2));
  expect(document.body.innerHTML).not.toContain(PASSWORD);
  expect(stored()).not.toContain(PASSWORD);
  expect(log).not.toHaveBeenCalled();
});

it("makes the first user an admin and says what it means", async () => {
  const { user } = setup({
    listUsers: async () => [],
    getSession: async () => ({ required: false, authenticated: true, role: "admin", name: null }),
  });
  expect(await screen.findByText(/Once there is a user, everyone does/)).toBeVisible();
  await user.click(button("Add user"));
  expect(screen.getByRole("combobox", { name: "Role" })).toHaveTextContent("admin");
});

it("changes only the role, or only the password", async () => {
  const changeUser = vi.fn(async () => RAVI);
  const { user } = setup({ changeUser });
  await user.click(await screen.findByRole("button", { name: "Change ravi" }));
  await user.click(screen.getByRole("combobox", { name: "Role" }));
  await user.click(screen.getByRole("option", { name: "trader" }));
  await user.click(button("Save"));
  expect(changeUser).toHaveBeenLastCalledWith("ravi", { role: "trader" });
  expect(await screen.findByText("ravi was changed.")).toBeVisible();

  await user.click(button("Change ravi"));
  const password = screen.getByLabelText(/New password/);
  expect(password).toHaveAttribute("type", "password");
  expect(password).toHaveAttribute("autocomplete", "new-password");
  await user.type(password, PASSWORD);
  await user.click(button("Save"));
  expect(changeUser).toHaveBeenLastCalledWith("ravi", { password: PASSWORD });
});

it("shows why the last admin can't be changed, and keeps the dialog open", async () => {
  const removeUser = vi
    .fn<HarnessApi["removeUser"]>()
    .mockRejectedValueOnce(
      new ApiError("conflict", "This is the last admin. Make another one first.", 409),
    );
  const { user } = setup({ removeUser });
  await user.click(await screen.findByRole("button", { name: "Remove asha" }));
  const question = screen.getByRole("alertdialog", { name: "Remove asha?" });
  expect(question).toHaveAccessibleDescription(/This is you\. You will be signed out/);
  await user.click(button("Remove user"));
  expect(await screen.findByRole("alert")).toHaveTextContent("This is the last admin.");
});

it("removes a user only after a question", async () => {
  let users = USERS;
  const removeUser = vi.fn(async (name: string) => {
    users = users.filter((item) => item.name !== name);
  });
  const { user } = setup({ removeUser, listUsers: async () => users });
  await user.click(await screen.findByRole("button", { name: "Remove ravi" }));
  await user.click(button("Go back"));
  expect(removeUser).not.toHaveBeenCalled();
  await user.click(button("Remove ravi"));
  await user.click(button("Remove user"));
  expect(removeUser).toHaveBeenCalledExactlyOnceWith("ravi");
  expect(await screen.findByText("ravi was removed and signed out.")).toBeVisible();
  await waitFor(() => expect(screen.queryByRole("row", { name: /ravi/ })).toBeNull());
  expect(screen.getByRole("region", { name: "Users" })).toHaveFocus();
});

it("asks to sign in again when the login is too old, then makes the change on a new press", async () => {
  const addUser = vi
    .fn<HarnessApi["addUser"]>()
    .mockRejectedValueOnce(tooOld())
    .mockResolvedValue(RAVI);
  const signIn = vi
    .fn<HarnessApi["signIn"]>()
    .mockRejectedValueOnce(new ApiError("unauthorized", "That password wasn't accepted.", 401))
    .mockResolvedValue();
  const { user } = setup({ addUser, signIn });
  await user.click(await screen.findByRole("button", { name: "Add user" }));
  await user.type(screen.getByLabelText("Name"), "meera");
  await user.type(screen.getByLabelText("Password"), `${PASSWORD}{Enter}`);

  const own = await screen.findByLabelText("Your password");
  expect(own).toHaveFocus();
  expect(own).toHaveAttribute("type", "password");
  expect(own).toHaveAccessibleDescription(/Nothing was changed.*as asha/);
  await user.type(own, "wrong{Enter}");
  expect(own).toHaveAccessibleDescription(/wasn't accepted/);
  expect(own).toHaveValue("");
  await user.type(own, "my own password{Enter}");
  expect(signIn).toHaveBeenLastCalledWith("my own password", "asha");

  expect(
    await screen.findByText(/You are signed in again\. Nothing was changed yet/),
  ).toBeVisible();
  expect(addUser).toHaveBeenCalledOnce();
  const add = button("Add user");
  expect(add).toHaveFocus();
  await user.click(add);
  expect(addUser).toHaveBeenCalledTimes(2);
  expect(addUser).toHaveBeenLastCalledWith(expect.objectContaining({ password: PASSWORD }));
  expect(stored()).not.toMatch(/password|horse/);
});

it("sends every limit with the changed one, the version and the reason", async () => {
  const setLimits = vi.fn(async (limits: LimitSet) => ({ ...limits, version: 4 }));
  const { user } = setup({ setLimits });
  const loss = await screen.findByLabelText("Loss this session, ₹");
  expect(screen.getByText(/rules of their own, which stay as they are: INFY\./)).toBeVisible();
  await user.clear(loss);
  await user.type(loss, "25000.50");
  const open = screen.getByLabelText("Stocks held or being bought");
  await user.clear(open);
  await user.type(open, "8");
  expect(loss).toHaveAccessibleDescription("Changed, was 30000.00");

  await user.click(button("Save limits"));
  expect(setLimits).not.toHaveBeenCalled();
  const reason = screen.getByLabelText(/^Reason/);
  expect(reason).toHaveAccessibleDescription(/Say why/);
  await user.type(reason, "Quieter week{Enter}");
  expect(setLimits).toHaveBeenCalledExactlyOnceWith(
    { ...LIMITS, max_daily_loss: "25000.50", max_open_positions: 8 },
    "Quieter week",
  );
  expect(await screen.findByText("Saved. These are the limits of version 4.")).toBeVisible();
  expect(reason).toHaveValue("");
});

it.each([
  ["Loss this session, ₹", "0", "Enter 0.01 or more."],
  ["Loss this session, ₹", "1.234", "Use at most two decimals."],
  ["Loss this session, ₹", "1,000", "Enter a number, without commas."],
  ["Largest stock, %", "0", "Enter more than 0."],
  ["Largest stock, %", "101", "Enter 100 or less."],
  ["Shares in one order", "2.5", "Enter a whole number."],
  ["New orders in one second", "10", "Enter 9 or less."],
])("refuses %s of %s", async (label, text, words) => {
  const setLimits = vi.fn<HarnessApi["setLimits"]>();
  const { user } = setup({ setLimits });
  const field = await screen.findByLabelText(label);
  await user.clear(field);
  await user.type(field, text);
  await user.type(screen.getByLabelText(/^Reason/), "Test{Enter}");
  expect(field).toBeInvalid();
  expect(field).toHaveAccessibleDescription(expect.stringContaining(words));
  await waitFor(() => expect(field).toHaveFocus());
  expect(setLimits).not.toHaveBeenCalled();
});

it("keeps the typed limits while the person signs in again", async () => {
  const setLimits = vi
    .fn<HarnessApi["setLimits"]>()
    .mockRejectedValueOnce(tooOld())
    .mockImplementation(async (limits) => ({ ...limits, version: 4 }));
  const { user } = setup({ setLimits, signIn: async () => {} });
  const loss = await screen.findByLabelText("Loss this session, ₹");
  await user.clear(loss);
  await user.type(loss, "25000");
  await user.type(screen.getByLabelText(/^Reason/), "Test{Enter}");
  await user.type(await screen.findByLabelText("Your password"), "my own password{Enter}");
  expect(loss).toHaveValue("25000");
  expect(button("Save limits")).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(await screen.findByText(/Saved\./)).toBeVisible();
  expect(screen.queryByText(/Nothing was changed yet/)).toBeNull();
});

it("loads the new limits when someone else changed them first", async () => {
  const getLimits = vi
    .fn<HarnessApi["getLimits"]>()
    .mockResolvedValueOnce(LIMITS)
    .mockResolvedValue({ ...LIMITS, version: 4, max_daily_loss: "10000.00" });
  const setLimits = vi
    .fn<HarnessApi["setLimits"]>()
    .mockRejectedValue(new ApiError("conflict", "The limits changed meanwhile.", 409));
  const { user } = setup({ getLimits, setLimits });
  const loss = await screen.findByLabelText("Loss this session, ₹");
  await user.clear(loss);
  await user.type(loss, "25000");
  await user.type(screen.getByLabelText(/^Reason/), "Test{Enter}");
  expect(await screen.findByRole("alert")).toHaveTextContent("The limits changed meanwhile.");
  await user.click(button("Load the new limits"));
  expect(await screen.findByText(/Loaded version 4/)).toBeVisible();
  expect(loss).toHaveValue("10000.00");
});

it("turns an account off and on, signs people out and resets their phone", async () => {
  const meera: User = {
    ...RAVI,
    name: "meera",
    disabled: true,
    two_step: true,
    sessions: 2,
    must_change_password: true,
  };
  const changeUser = vi.fn(async () => meera);
  const signOutUser = vi.fn(async () => {});
  const resetTwoStep = vi.fn(async () => {});
  const { user } = setup({
    listUsers: async () => [ASHA, RAVI, meera],
    changeUser,
    signOutUser,
    resetTwoStep,
  });
  const pick = async (name: string, item: RegExp, press: string) => {
    await user.click(await screen.findByRole("button", { name: `More for ${name}` }));
    await user.click(screen.getByRole("menuitem", { name: item }));
    await user.click(button(press));
  };
  await pick("ravi", /Turn account off/, "Turn off");
  expect(changeUser).toHaveBeenLastCalledWith("ravi", { disabled: true });
  expect(await screen.findByText("ravi was turned off and signed out.")).toBeVisible();
  expect(screen.getByRole("row", { name: /meera Turned off/ })).toBeVisible();
  await pick("meera", /Turn account on/, "Turn on");
  expect(changeUser).toHaveBeenLastCalledWith("meera", { disabled: false });
  await pick("meera", /Sign out everywhere/, "Sign out");
  expect(signOutUser).toHaveBeenCalledExactlyOnceWith("meera");
  await pick("meera", /Reset two-step/, "Reset");
  expect(resetTwoStep).toHaveBeenCalledExactlyOnceWith("meera");

  // What can't be done says why.
  await user.click(button("More for asha"));
  expect(
    screen.getByRole("menuitem", { name: /Turn account off \(this is you\)/ }),
  ).toHaveAttribute("aria-disabled", "true");
});

it("makes a temporary password that can be read and passed on", async () => {
  const addUser = vi.fn<HarnessApi["addUser"]>().mockResolvedValue(RAVI);
  const { user } = setup({ addUser });
  await user.click(await screen.findByRole("button", { name: "Add user" }));
  await user.type(screen.getByLabelText("Name"), "meera");
  await user.click(button("Generate"));
  const field = screen.getByLabelText<HTMLInputElement>("Password");
  expect(field).toHaveAttribute("type", "text");
  expect(field.value).toMatch(/^[a-z2-9]{4}(-[a-z2-9]{4}){3}$/);
  const { value } = field;
  await user.click(button("Add user"));
  expect(addUser.mock.calls[0]?.[0].password).toBe(value);
});

it("asks for the code too when the person who signs in again has two-step sign-in", async () => {
  const changeUser = vi
    .fn<HarnessApi["changeUser"]>()
    .mockRejectedValueOnce(tooOld())
    .mockResolvedValue(RAVI);
  const signInWithCode = vi.fn(async () => {});
  const { user } = setup({ changeUser, signIn: async () => "code" as const, signInWithCode });
  await user.click(await screen.findByRole("button", { name: "More for ravi" }));
  await user.click(screen.getByRole("menuitem", { name: /Turn account off/ }));
  await user.click(button("Turn off"));
  await user.type(await screen.findByLabelText("Your password"), "my own password{Enter}");
  const code = await screen.findByLabelText("Code");
  expect(code).toHaveFocus();
  await user.type(code, "123456{Enter}");
  expect(signInWithCode).toHaveBeenCalledExactlyOnceWith("123456");
  await user.click(button("Turn off"));
  expect(changeUser).toHaveBeenCalledTimes(2);
});

it("shows the roles and the fixed limits in the sample, which has no users", async () => {
  renderPanel(<AdminPanel />, createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 }));
  expect(await screen.findByRole("heading", { name: "What each role may do" })).toBeVisible();
  expect(await screen.findByRole("row", { name: /^Value of one order ₹/ })).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("creates an invitation link using the shadcn Select", async () => {
  const invite = vi.fn(async () => ({
    id: "inv-1",
    secret: "join-secret",
    expires_at: "2026-12-30T00:00:00Z",
    sent_to: null,
    mail_failed: false,
  }));
  const { user } = renderPanel(<InvitationsSection />, {
    ...signedInAs("admin"),
    listInvitations: async () => [],
    listUsers: async () => USERS,
    getSignInWays: async () => ({
      company: null,
      forgot_password: false,
      setup: null,
    }),
    invite,
  });
  await user.click(await screen.findByRole("combobox", { name: "Who is it for?" }));
  await user.click(screen.getByRole("option", { name: "Someone new, as a trader" }));
  await user.click(screen.getByRole("button", { name: "Make a link" }));
  expect(invite).toHaveBeenCalledWith("trader");
  expect(await screen.findByDisplayValue(/join#join-secret/)).toBeVisible();
});
