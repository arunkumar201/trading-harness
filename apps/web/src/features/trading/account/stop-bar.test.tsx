import type { ReactNode } from "react";
import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { AccountSnapshot, TradingState } from "@/api/types";
import { makeAccountIn, renderPanel, signedInAs } from "@/test/render";

import { OnlySells } from "./only-sells";
import { StopBar } from "./stop-bar";

type SetTradingState = HarnessApi["setTradingState"];

function setup(ui: ReactNode, start: AccountSnapshot, methods: Partial<HarnessApi> = {}) {
  const backend = { account: start };
  const setTradingState = vi.fn<SetTradingState>(async (state, reason) => {
    backend.account = makeAccountIn(state, reason);
    return backend.account;
  });
  const view = renderPanel(ui, {
    getAccount: async () => backend.account,
    setTradingState,
    ...methods,
  });
  return { ...view, setTradingState };
}

it.each<[TradingState, string]>([
  ["HALTED", "Trading is stopped"],
  ["REDUCING", "Only sells are allowed"],
])("says what %s means and why", async (state, words) => {
  setup(<StopBar />, makeAccountIn(state, "The market moved too fast."));
  const bar = await screen.findByRole("status", { name: "Trading state" });
  expect(bar).toHaveTextContent(words);
  expect(bar).toHaveTextContent("The market moved too fast.");
});

it("shows nothing while trading is allowed", async () => {
  const { container } = setup(<StopBar />, makeAccountIn("ACTIVE"));
  await waitFor(() => expect(container).toBeEmptyDOMElement());
});

it("limits trading to sells only after a question", async () => {
  const { user, setTradingState } = setup(<OnlySells />, makeAccountIn("ACTIVE"));
  await user.click(await screen.findByRole("button", { name: "Allow only sells" }));
  const dialog = screen.getByRole("alertdialog", { name: "Allow only sells?" });
  expect(dialog).toHaveAccessibleDescription(/waiting buys are cancelled/);
  expect(setTradingState).not.toHaveBeenCalled();
  await user.click(within(dialog).getByRole("button", { name: "Allow only sells" }));
  expect(setTradingState).toHaveBeenCalledExactlyOnceWith(
    "REDUCING",
    expect.stringMatching(/by hand/),
  );
  await waitFor(() => expect(screen.queryByRole("button")).toBeNull());
});

it("takes the password when the sign-in is not a recent one", async () => {
  const setTradingState = vi
    .fn<SetTradingState>()
    .mockRejectedValueOnce(new ApiError("fresh_login_required", "Log in again first.", 403))
    .mockResolvedValue(makeAccountIn("REDUCING", "By hand"));
  const signIn = vi.fn<HarnessApi["signIn"]>().mockResolvedValue();
  const { user } = setup(<OnlySells />, makeAccountIn("HALTED"), {
    ...signedInAs("trader"),
    setTradingState,
    signIn,
  });
  await user.click(await screen.findByRole("button", { name: "Allow only sells" }));
  const dialog = within(screen.getByRole("alertdialog"));
  await user.click(dialog.getByRole("button", { name: "Allow only sells" }));
  await user.type(await dialog.findByLabelText("Password"), "a password{Enter}");
  expect(signIn).toHaveBeenCalledExactlyOnceWith("a password", "asha");
  await waitFor(() => expect(setTradingState).toHaveBeenCalledTimes(2));
});

it("a viewer can't press it, and hears why", async () => {
  const { setTradingState } = setup(<OnlySells />, makeAccountIn("ACTIVE"), signedInAs("viewer"));
  const button = await screen.findByRole("button", { name: "Allow only sells" });
  await waitFor(() => expect(button).toBeDisabled());
  expect(button).toHaveAttribute("title", expect.stringContaining("needs a trader"));
  expect(setTradingState).not.toHaveBeenCalled();
});
