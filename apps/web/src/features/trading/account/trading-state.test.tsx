import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { useAccount } from "@/api/queries";
import type { AccountSnapshot, Session, TradingState } from "@/api/types";
import { makeAccount, makeAccountIn, renderPanel } from "@/test/render";

import { AccountFigures } from "./account-figures";
import { TradingControls } from "./trading-controls";

type SetKillSwitch = HarnessApi["setKillSwitch"];

function Strip() {
  const { refetch } = useAccount();
  return (
    <>
      <TradingControls />
      <AccountFigures />
      <button onClick={() => void refetch()}>Look again</button>
      <input aria-label="Elsewhere" onKeyDown={(event) => event.stopPropagation()} />
    </>
  );
}

/** A backend that keeps the state, as the real one does. */
function setup(start: AccountSnapshot = makeAccount(), methods: Partial<HarnessApi> = {}) {
  const backend = { account: start };
  const setKillSwitch = vi.fn<SetKillSwitch>(async (engaged, reason) => {
    backend.account = engaged ? makeAccountIn("HALTED", reason) : makeAccountIn("ACTIVE");
    return backend.account;
  });
  const view = renderPanel(<Strip />, {
    getAccount: async () => backend.account,
    setKillSwitch,
    ...methods,
  });
  return { ...view, backend, setKillSwitch };
}

const stopButton = () => screen.findByRole("button", { name: "Stop trading" });
const allowButton = () => screen.findByRole("button", { name: "Allow trading again" });
const shortcut = "{Control>}{Shift>}{Backspace}{/Shift}{/Control}";

it.each<[TradingState, string, boolean, boolean]>([
  ["ACTIVE", "Active", true, false],
  ["REDUCING", "Reducing only", true, true],
  ["HALTED", "Halted", false, true],
])("says %s in words, with the reason", async (state, word, canStop, canAllow) => {
  setup(makeAccountIn(state, state === "ACTIVE" ? null : "Loss limit."));
  const shown = await screen.findByText(word);
  expect(shown).toBeVisible();
  expect(shown.closest("[role=status]")).toHaveTextContent(
    state === "ACTIVE" ? /^Trading: Active$/ : `Trading: ${word}. Loss limit.`,
  );
  expect(screen.queryAllByRole("button", { name: "Stop trading" })).toHaveLength(canStop ? 1 : 0);
  expect(screen.queryAllByRole("button", { name: "Allow trading again" })).toHaveLength(
    canAllow ? 1 : 0,
  );
});

it("stops with one press, then takes a reason with another", async () => {
  const { user, setKillSwitch } = setup();
  await user.click(await stopButton());
  expect(setKillSwitch).toHaveBeenCalledExactlyOnceWith(true, expect.stringMatching(/by hand/));
  expect(await screen.findByText("Halted")).toBeInTheDocument();
  const question = await screen.findByRole("dialog", { name: "Trading is stopped. Why?" });
  await user.click(within(question).getByRole("button", { name: "Prices look wrong" }));
  expect(setKillSwitch).toHaveBeenLastCalledWith(true, "Prices look wrong");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.getByTitle("Prices look wrong")).toHaveTextContent("Halted");
});

it("takes a reason in the person's own words, and none at all", async () => {
  const { user, setKillSwitch } = setup();
  await user.click(await stopButton());
  const words = await screen.findByRole("textbox", { name: "Another reason" });
  await user.type(words, "  {Enter}");
  expect(setKillSwitch).toHaveBeenCalledOnce();
  await user.type(words, "Lunch{Enter}");
  expect(setKillSwitch).toHaveBeenLastCalledWith(true, "Lunch");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

  await user.click(await allowButton());
  await user.click(await allowButton());
  await user.click(await stopButton());
  await screen.findByRole("dialog");
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByText("Halted")).toBeInTheDocument();
  expect(setKillSwitch).toHaveBeenCalledTimes(4);
});

it("doesn't stop trading anew with a late reason once it is allowed again", async () => {
  const { user, backend } = setup();
  await user.click(await stopButton());
  await screen.findByRole("dialog");
  backend.account = makeAccount();
  fireEvent.click(screen.getByText("Look again"));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

it("stops from the keyboard wherever the focus is, and once for a held key", async () => {
  const { user, setKillSwitch } = setup();
  await stopButton();
  await user.click(screen.getByRole("textbox", { name: "Elsewhere" }));
  await user.keyboard("{Backspace}{Control>}{Backspace}{/Control}");
  fireEvent.keyDown(document.body, {
    key: "Backspace",
    ctrlKey: true,
    shiftKey: true,
    repeat: true,
  });
  expect(setKillSwitch).not.toHaveBeenCalled();
  await user.keyboard(shortcut);
  expect(setKillSwitch).toHaveBeenCalledOnce();
  expect(await screen.findByText("Halted")).toBeInTheDocument();
});

it("sends the shortcut's stop also when the page says Halted, and keeps the reason", async () => {
  const { user, setKillSwitch } = setup(makeAccountIn("HALTED", "Loss limit."));
  await screen.findByText("Halted");
  await user.keyboard(shortcut);
  expect(setKillSwitch).toHaveBeenCalledExactlyOnceWith(true, "Loss limit.");
  await act(async () => {});
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("can stop trading while the account doesn't load", async () => {
  const { user, setKillSwitch } = setup(undefined, {
    getAccount: async () => {
      throw new ApiError("unavailable", "No prices.", 503);
    },
  });
  expect(await screen.findByText("Paper account did not load")).toBeInTheDocument();
  await user.click(await stopButton());
  expect(setKillSwitch).toHaveBeenCalledOnce();
  expect(await screen.findByText("Halted")).toBeInTheDocument();
});

it("doesn't ask to allow trading on the second click of a double click", async () => {
  const { user, setKillSwitch } = setup(makeAccountIn("HALTED", "Loss limit."));
  fireEvent.click(await allowButton(), { detail: 2 });
  expect(screen.queryByRole("alertdialog")).toBeNull();
  await user.click(await allowButton());
  expect(screen.getByRole("alertdialog")).toHaveAccessibleDescription(/stopped now: Loss limit\./);
  expect(setKillSwitch).not.toHaveBeenCalled();
});

it("is loud when a stop fails, and can be pressed again there", async () => {
  const setKillSwitch = vi
    .fn<SetKillSwitch>()
    .mockRejectedValueOnce(new ApiError("timeout", "The backend took too long."))
    .mockResolvedValue(makeAccountIn("HALTED", "By hand"));
  const { user } = setup(undefined, { setKillSwitch });
  await user.click(await stopButton());
  const dialog = await screen.findByRole("alertdialog", { name: "Trading may not be stopped" });
  expect(within(dialog).getByRole("alert")).toHaveTextContent("The backend took too long.");
  await user.click(within(dialog).getByRole("button", { name: "Stop trading" }));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(screen.getByText("Halted")).toBeInTheDocument();
});

it("an account that was asked for before the stop can't bring Active back", async () => {
  const answers: ((account: AccountSnapshot) => void)[] = [];
  const getAccount = vi
    .fn<HarnessApi["getAccount"]>()
    .mockResolvedValueOnce(makeAccount())
    .mockImplementation(() => new Promise((resolve) => answers.push(resolve)));
  const { user } = setup(undefined, { getAccount });
  await stopButton();
  await user.click(screen.getByText("Look again"));
  await user.click(await stopButton());
  expect(await screen.findByText("Halted")).toBeInTheDocument();
  await act(async () => answers.forEach((answer) => answer(makeAccount())));
  expect(screen.getByText("Halted")).toBeInTheDocument();
});

async function pressAllow(methods: Partial<HarnessApi>) {
  const view = setup(makeAccountIn("HALTED", "Loss limit."), methods);
  await view.user.click(await allowButton());
  const dialog = screen.getByRole("alertdialog", { name: "Allow paper trading again?" });
  await view.user.click(within(dialog).getByRole("button", { name: "Allow trading again" }));
  return { ...view, dialog };
}

it("allows trading again after a question", async () => {
  const { setKillSwitch } = await pressAllow({});
  expect(setKillSwitch).toHaveBeenCalledExactlyOnceWith(false, expect.any(String));
  expect(await screen.findByText("Active")).toBeInTheDocument();
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

it("takes the password in the dialog when the sign-in is not a recent one", async () => {
  const setKillSwitch = vi
    .fn<SetKillSwitch>()
    .mockRejectedValueOnce(new ApiError("fresh_login_required", "Log in again first.", 403))
    .mockResolvedValue(makeAccount());
  const signIn = vi
    .fn<HarnessApi["signIn"]>()
    .mockRejectedValueOnce(new ApiError("unauthorized", "That password wasn't accepted.", 401))
    .mockResolvedValue();
  const { user, dialog } = await pressAllow({ setKillSwitch, signIn });
  const password = await within(dialog).findByLabelText("Password");
  expect(password).toHaveFocus();
  expect(password).toHaveAccessibleDescription(/not a recent one/);
  await user.keyboard("{Enter}");
  expect(signIn).not.toHaveBeenCalled();

  await user.type(password, "wrong password{Enter}");
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(
    "That password wasn't accepted. Trading stays stopped.",
  );
  expect(password).toHaveValue("");
  expect(setKillSwitch).toHaveBeenCalledOnce();

  await user.type(password, "right password");
  await user.click(within(dialog).getByRole("button", { name: "Sign in and allow" }));
  expect(signIn).toHaveBeenLastCalledWith("right password");
  expect(await screen.findByText("Active")).toBeInTheDocument();
  expect(setKillSwitch).toHaveBeenCalledTimes(2);
});

it("says why a person may not allow trading, and offers no button that can't work", async () => {
  const why = "Only a person who is logged in can do this.";
  const { dialog } = await pressAllow({
    setKillSwitch: async () => {
      throw new ApiError("forbidden", why, 403);
    },
  });
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(
    `You can't allow trading again. ${why} Trading stays stopped.`,
  );
  expect(within(dialog).queryByRole("button", { name: /allow/i })).toBeNull();
  expect(within(dialog).queryByLabelText("Password")).toBeNull();
  expect(within(dialog).getByRole("button", { name: "Go back" })).toBeEnabled();
});

it("shows what blocks it, such as a loss limit, and claims nothing after a timeout", async () => {
  const setKillSwitch = vi
    .fn<SetKillSwitch>()
    .mockRejectedValueOnce(new ApiError("conflict", "The loss is over its limit.", 409))
    .mockRejectedValueOnce(new ApiError("timeout", "The backend took too long."));
  const { user, dialog } = await pressAllow({ setKillSwitch });
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(
    "The loss is over its limit. Trading stays stopped.",
  );
  await user.click(within(dialog).getByRole("button", { name: "Allow trading again" }));
  await waitFor(() =>
    expect(within(dialog).getByRole("alert")).toHaveTextContent(/^The backend took too long\.$/),
  );
});

const signedIn = (role: Session["role"], name: string | null): Partial<HarnessApi> => ({
  getSession: async () => ({ required: true, authenticated: true, role, name }),
});

it("tells a trader who is not an admin why they can't allow trading, before they try", async () => {
  const { user, setKillSwitch } = setup(
    makeAccountIn("HALTED", "Loss limit."),
    signedIn("trader", "asha"),
  );
  await user.click(await allowButton());
  const dialog = screen.getByRole("alertdialog");
  expect(within(dialog).getByRole("alert")).toHaveTextContent(
    "Only an admin can allow trading again. You are signed in as asha, a trader. Ask an admin to do it. Trading stays stopped.",
  );
  expect(within(dialog).queryByRole("button", { name: /allow/i })).toBeNull();
  expect(setKillSwitch).not.toHaveBeenCalled();
});

it("sees a new role when the question is opened, without loading the page again", async () => {
  const getSession = vi
    .fn<HarnessApi["getSession"]>()
    .mockResolvedValueOnce({ required: true, authenticated: true, role: "trader", name: "asha" })
    .mockResolvedValue({ required: true, authenticated: true, role: "admin", name: "asha" });
  const { user } = setup(makeAccountIn("HALTED", "Loss limit."), { getSession });
  await user.click(await allowButton());
  const dialog = screen.getByRole("alertdialog");
  await user.click(await within(dialog).findByRole("button", { name: "Allow trading again" }));
  expect(await screen.findByText("Active")).toBeInTheDocument();
});

it("signs the same person in again, not the owner", async () => {
  const signIn = vi.fn<HarnessApi["signIn"]>().mockResolvedValue();
  const { user, dialog } = await pressAllow({
    ...signedIn("admin", "ravi"),
    signIn,
    setKillSwitch: vi
      .fn<SetKillSwitch>()
      .mockRejectedValueOnce(new ApiError("fresh_login_required", "Log in again first.", 403))
      .mockResolvedValue(makeAccount()),
  });
  const password = await within(dialog).findByLabelText("Password");
  expect(password).toHaveAccessibleDescription(/the password of ravi/);
  await user.type(password, "secret{Enter}");
  expect(signIn).toHaveBeenCalledExactlyOnceWith("secret", "ravi");
  expect(await screen.findByText("Active")).toBeInTheDocument();
});

it("asks for the code too of someone with two-step sign-in", async () => {
  const setKillSwitch = vi
    .fn<SetKillSwitch>()
    .mockRejectedValueOnce(new ApiError("fresh_login_required", "Log in again first.", 403))
    .mockResolvedValue(makeAccount());
  const signInWithCode = vi.fn<HarnessApi["signInWithCode"]>().mockResolvedValue();
  const { user, dialog } = await pressAllow({
    ...signedIn("admin", "ravi"),
    signIn: async () => "code",
    signInWithCode,
    setKillSwitch,
  });
  await user.type(await within(dialog).findByLabelText("Password"), "secret{Enter}");
  const code = await within(dialog).findByLabelText("Code");
  expect(code).toHaveFocus();
  expect(setKillSwitch).toHaveBeenCalledOnce();
  await user.type(code, "123456{Enter}");
  expect(signInWithCode).toHaveBeenCalledExactlyOnceWith("123456");
  expect(await screen.findByText("Active")).toBeInTheDocument();
});

it("tells a viewer that trading goes on and who can stop it", async () => {
  const { user } = setup(undefined, {
    setKillSwitch: async () => {
      throw new ApiError("forbidden", "Your login can't do this. It needs trader rights.", 403);
    },
  });
  await user.click(await stopButton());
  const dialog = await screen.findByRole("alertdialog", { name: "You can't stop trading" });
  expect(dialog).toHaveTextContent(/Trading goes on\. Ask a trader or an admin/);
  expect(within(dialog).queryByRole("button", { name: "Stop trading" })).toBeNull();
});
