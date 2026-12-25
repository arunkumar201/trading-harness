import { screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { makeAccount, renderPanel, signedInAs } from "@/test/render";

import { ResetAccount } from "./reset-account";

const setup = (methods: Partial<HarnessApi> = {}) =>
  renderPanel(<ResetAccount />, { kind: "api", ...signedInAs("admin"), ...methods });
const open = () => screen.findByRole("button", { name: "Reset the practice account" });

it("resets with the cash and the reason that were typed, once both are there", async () => {
  const resetAccount = vi.fn(async () => makeAccount());
  const { user } = setup({ resetAccount });
  await user.click(await open());
  const cash = screen.getByRole("textbox", { name: /Starting cash/ });
  expect(cash).toHaveValue("1000000");
  await user.clear(cash);
  await user.type(cash, "500");
  await user.click(screen.getByRole("button", { name: "Reset account" }));
  expect(cash).toHaveAccessibleDescription(/from ₹10,000 to ₹10,00,00,000/);
  const reason = screen.getByRole("textbox", { name: /Reason/ });
  expect(reason).toHaveAccessibleDescription(/Say why/);
  expect(resetAccount).not.toHaveBeenCalled();

  await user.clear(cash);
  await user.type(cash, "2,50,000.50");
  await user.type(reason, " A new plan ");
  await user.click(screen.getByRole("button", { name: "Reset account" }));
  expect(resetAccount).toHaveBeenCalledExactlyOnceWith("250000.50", "A new plan");
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
});

it("takes the password when the sign-in is not a recent one, and goes on", async () => {
  const resetAccount = vi
    .fn<HarnessApi["resetAccount"]>()
    .mockRejectedValueOnce(new ApiError("fresh_login_required", "Log in again.", 403))
    .mockResolvedValue(makeAccount());
  const signIn = vi.fn(async () => {});
  const { user } = setup({ resetAccount, signIn });
  await user.click(await open());
  await user.type(screen.getByRole("textbox", { name: /Reason/ }), "Again");
  await user.click(screen.getByRole("button", { name: "Reset account" }));
  await user.type(await screen.findByLabelText("Password"), "my password");
  await user.click(screen.getByRole("button", { name: "Sign in and reset" }));
  await waitFor(() => expect(resetAccount).toHaveBeenCalledTimes(2));
  expect(resetAccount).toHaveBeenLastCalledWith("1000000", "Again");
});

it("is not there for a trader", async () => {
  setup(signedInAs("trader"));
  await waitFor(() => expect(screen.queryByRole("button")).toBeNull());
});
