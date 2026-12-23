import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import { useAccount } from "@/api/queries";
import type { AccountSnapshot } from "@/api/types";
import { makeAccount, makeQuote, renderPanel } from "@/test/render";

import { makeOrder, makePosition } from "../test-data";
import { AccountStrip } from "./account-strip";

it("shows live equity and profit since the start, and counts held cash once", async () => {
  const account = makeAccount({
    cash: "999000",
    positions: [makePosition()],
    orders: [makeOrder()],
  });
  const { tick } = renderPanel(<AccountStrip />, { getAccount: async () => account });
  expect(await screen.findByText("₹10,00,000")).toBeInTheDocument();
  tick(makeQuote("RELIANCE", 150));
  expect(screen.getByText("₹10,00,500")).toBeInTheDocument();
  expect(screen.getByText("+₹500.00 +0.05%")).toBeInTheDocument();
  expect(screen.getByText("₹9,99,000")).toBeInTheDocument();
});

it("shows a large amount with its last digit right", async () => {
  const account = makeAccount({ cash: "100000000.01", starting_cash: "100000000.00" });
  renderPanel(<AccountStrip />, { getAccount: async () => account });
  // Equity and cash.
  expect(await screen.findAllByTitle("₹10,00,00,000.01")).toHaveLength(2);
  expect(screen.getByText(/^\+₹0\.01/)).toBeInTheDocument();
});

it("stops trading after a question, and allows it again after another", async () => {
  let account: AccountSnapshot = makeAccount();
  const setKillSwitch = vi.fn(async (engaged: boolean, reason: string) => {
    account = makeAccount({ kill_switch: { engaged, reason } });
    return account;
  });
  const { user } = renderPanel(<AccountStrip />, {
    getAccount: async () => account,
    setKillSwitch,
  });

  await user.click(await screen.findByRole("button", { name: "Stop trading" }));
  const question = screen.getByRole("alertdialog", { name: "Stop paper trading?" });
  expect(question).toHaveAccessibleDescription(/blocks new paper orders and cancels/);
  await user.click(screen.getByRole("button", { name: "Go back" }));
  expect(setKillSwitch).not.toHaveBeenCalled();

  await user.click(screen.getByRole("button", { name: "Stop trading" }));
  await user.click(screen.getByRole("button", { name: "Stop trading" }));
  expect(await screen.findByText("Trading stopped")).toBeInTheDocument();
  expect(setKillSwitch).toHaveBeenLastCalledWith(true, expect.any(String));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());

  await user.click(screen.getByRole("button", { name: "Allow trading again" }));
  await user.click(screen.getByRole("button", { name: "Allow trading again" }));
  await waitFor(() => expect(screen.queryByText("Trading stopped")).toBeNull());
  expect(setKillSwitch).toHaveBeenLastCalledWith(false, expect.any(String));
});

function WithRefresh() {
  const { refetch } = useAccount();
  return (
    <>
      <AccountStrip />
      <button onClick={() => void refetch()}>Look again</button>
    </>
  );
}

it("still stops when the switch turned itself on while the question was open", async () => {
  let engaged = false;
  const setKillSwitch = vi.fn(async (on: boolean, reason: string) =>
    makeAccount({ kill_switch: { engaged: on, reason } }),
  );
  const { user } = renderPanel(<WithRefresh />, {
    getAccount: async () => makeAccount({ kill_switch: { engaged, reason: null } }),
    setKillSwitch,
  });
  await user.click(await screen.findByRole("button", { name: "Stop trading" }));
  engaged = true;
  fireEvent.click(screen.getByText("Look again"));
  await screen.findByText("Trading stopped");
  const question = screen.getByRole("alertdialog", { name: "Stop paper trading?" });
  await user.click(within(question).getByRole("button", { name: "Stop trading" }));
  expect(setKillSwitch).toHaveBeenCalledExactlyOnceWith(true, expect.any(String));
});

it("stays open and says so when stopping fails", async () => {
  const { user } = renderPanel(<AccountStrip />, {
    getAccount: async () => makeAccount(),
    setKillSwitch: async () => {
      throw new ApiError("network", "The backend can't be reached.");
    },
  });
  await user.click(await screen.findByRole("button", { name: "Stop trading" }));
  await user.click(screen.getByRole("button", { name: "Stop trading" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The backend can't be reached.");
  expect(screen.getByRole("alertdialog")).toBeVisible();
});

it("says to sign in again when allowing trades needs a recent sign-in", async () => {
  const { user } = renderPanel(<AccountStrip />, {
    getAccount: async () => makeAccount({ kill_switch: { engaged: true, reason: "Stopped" } }),
    setKillSwitch: async () => {
      throw new ApiError("fresh_login_required", "Log in again first.", 403);
    },
  });
  await user.click(await screen.findByRole("button", { name: "Allow trading again" }));
  const dialog = screen.getByRole("alertdialog");
  await user.click(within(dialog).getByRole("button", { name: "Allow trading again" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(/Sign out and sign in again/);
});
