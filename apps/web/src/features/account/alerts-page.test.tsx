import { screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { AlertChoices, AlertKind } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { AlertsPage } from "./alerts-page";

const KINDS: AlertKind[] = ["stop", "price", "news", "feed", "account", "forecast"];
const NOTHING_CHOSEN: AlertChoices = {
  kinds: KINDS.map((kind) => ({ kind, in_app: true, email: false })),
  always_in_app: ["account", "stop"],
  quiet: null,
  time_zone: "Asia/Kolkata",
  address: "mira@acme.example",
  confirmed: false,
  can_mail: true,
};
const show = (methods: Partial<HarnessApi>) =>
  renderPanel(<AlertsPage />, { ...signedInAs("viewer"), ...methods });
const named = (name: string) => screen.getByRole("switch", { name });

it("saves what each kind does, and the quiet hours", async () => {
  const saveAlertChoices = vi.fn<HarnessApi["saveAlertChoices"]>(async (change) => ({
    ...NOTHING_CHOSEN,
    ...change,
  }));
  const { user } = show({ getAlertChoices: async () => NOTHING_CHOSEN, saveAlertChoices });
  await user.click(await screen.findByRole("switch", { name: "Prices, by e-mail" }));
  expect(screen.getByText(/until your address above is confirmed/)).toBeVisible();
  await user.click(named("News, in the app"));
  await user.click(named("Quiet hours"));
  await user.selectOptions(screen.getByLabelText("Your time zone"), "America/New_York");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Saved.")).toBeVisible();
  expect(saveAlertChoices).toHaveBeenCalledExactlyOnceWith({
    kinds: KINDS.map((kind) => ({ kind, in_app: kind !== "news", email: kind === "price" })),
    quiet: { start: "22:00", end: "07:00" },
    time_zone: "America/New_York",
  });
});

it("never lets anyone hide a stop of trading or a warning about the account", async () => {
  show({ getAlertChoices: async () => NOTHING_CHOSEN });
  expect(
    await screen.findByRole("switch", { name: "Trading was stopped, in the app" }),
  ).toBeDisabled();
  expect(named("Warnings about the account, in the app")).toBeDisabled();
  expect(named("Trading was stopped, by e-mail")).toBeEnabled();
});

it("confirms the address with a code", async () => {
  const confirmAlertCode = vi.fn(async () => ({ ...NOTHING_CHOSEN, confirmed: true }));
  const sendAlertCode = vi.fn(async () => NOTHING_CHOSEN);
  const { user } = show({
    getAlertChoices: async () => NOTHING_CHOSEN,
    sendAlertCode,
    confirmAlertCode,
  });
  await user.click(await screen.findByRole("button", { name: "Mail me a code" }));
  expect(await screen.findByText(/A code is on its way/)).toBeVisible();
  await user.type(screen.getByLabelText("Code from the mail"), "AB12");
  await user.click(screen.getByRole("button", { name: "Confirm" }));
  expect(await screen.findByText("Confirmed")).toBeVisible();
  expect(confirmAlertCode).toHaveBeenCalledExactlyOnceWith("AB12");
});

it("says why there is nothing to choose without an account", async () => {
  const why = new ApiError("conflict", "This is for someone with an account.", 409);
  show({ getAlertChoices: vi.fn<HarnessApi["getAlertChoices"]>().mockRejectedValue(why) });
  expect(await screen.findByText("This is for someone with an account.")).toBeVisible();
});
