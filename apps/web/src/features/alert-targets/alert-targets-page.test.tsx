import { screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { AlertTarget } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { AlertTargetsPage } from "./alert-targets-page";

const target = (channel: AlertTarget["channel"], more: Partial<AlertTarget> = {}): AlertTarget => ({
  channel,
  available: true,
  set: false,
  enabled: false,
  confirmed: false,
  shown: null,
  ...more,
});

it("shows the key of a new webhook once", async () => {
  const setAlertWebhook = vi.fn(async () => "whsec_new");
  const { user } = renderPanel(<AlertTargetsPage />, {
    ...signedInAs("admin"),
    listAlertTargets: async () => [target("webhook")],
    setAlertWebhook,
  });
  const card = within(await screen.findByRole("region", { name: "Webhook" }));
  await user.type(card.getByLabelText(/^Address/), "https://hooks.example.com/desk");
  await user.click(card.getByRole("button", { name: "Save" }));
  expect(await card.findByText("whsec_new")).toBeVisible();
  expect(setAlertWebhook).toHaveBeenCalledExactlyOnceWith("https://hooks.example.com/desk");
  await user.click(card.getByRole("button", { name: "Close" }));
  expect(card.queryByText("whsec_new")).toBeNull();
});

it("asks for the code before an address counts", async () => {
  const confirmAlertEmail = vi.fn(async () => []);
  const { user } = renderPanel(<AlertTargetsPage />, {
    ...signedInAs("admin"),
    listAlertTargets: async () => [
      target("email", { set: true, enabled: true, shown: "desk@example.com" }),
    ],
    confirmAlertEmail,
  });
  expect(await screen.findByText("Not confirmed")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Send a test" })).toBeNull();
  await user.type(screen.getByLabelText("Code from the mail"), "AB12");
  await user.click(screen.getByRole("button", { name: "Confirm" }));
  expect(confirmAlertEmail).toHaveBeenCalledExactlyOnceWith("AB12");
});

it("is for admins only", async () => {
  renderPanel(<AlertTargetsPage />, signedInAs("trader"));
  expect(await screen.findByText("For admins only")).toBeVisible();
});
