import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { Billing, Plan } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { PlanPage } from "./plan-page";

const plan = (key: Plan["key"], name: string, seats: number | null): Plan => ({
  key,
  name,
  about: `About ${name}.`,
  limits: {
    seats,
    alerts: 10,
    assistant_messages: 100,
    research_runs: 10,
    backtests: 20,
    ai_cost: 5_000_000,
  },
  price: null,
  trial_days: key === "trial" ? 14 : null,
});
const TRIAL = plan("trial", "Trial", 3);
const TEAM = plan("team", "Team", 10);
const BILLING: Billing = {
  plan: TRIAL,
  status: "trial",
  trial_ends_at: "2027-01-07T06:00:00Z",
  resets_on: "2027-01-01",
  usage: [
    { meter: "seats", used: 1, limit: 3, own_limit: false, monthly: false },
    { meter: "alerts", used: null, limit: 10, own_limit: false, monthly: false },
    { meter: "assistant_messages", used: 100, limit: 100, own_limit: false, monthly: true },
    { meter: "research_runs", used: 9, limit: 10, own_limit: false, monthly: true },
    { meter: "backtests", used: 0, limit: 20, own_limit: false, monthly: true },
    { meter: "ai_cost", used: 1_250_000, limit: 5_000_000, own_limit: false, monthly: true },
  ],
  plans: [TRIAL, TEAM, plan("business", "Business", 50)],
  provider: { name: "Sample billing", sample: true },
};

const show = (methods: Partial<HarnessApi> = {}) =>
  renderPanel(<PlanPage />, {
    ...signedInAs("admin"),
    getBilling: async () => BILLING,
    ...methods,
  });

beforeEach(() => history.replaceState(null, "", "/account/plan"));
afterEach(() => history.replaceState(null, "", "/"));

it("shows what is used, and what is used up", async () => {
  show();
  const messages = await screen.findByRole("meter", { name: "Assistant messages" });
  expect(messages).toHaveAttribute("aria-valuetext", "100 of 100");
  expect(screen.getByRole("meter", { name: "AI budget" })).toHaveAttribute(
    "aria-valuetext",
    "$1.25 of $5.00",
  );
  expect(screen.getByText("Used up")).toBeVisible();
  expect(screen.getByText("Almost full")).toBeVisible();
  expect(screen.getByText("Not counted here")).toBeVisible();
  expect(screen.getByText("Sample billing, nothing is charged")).toBeVisible();
});

it("says that no price is set, and asks for no card", async () => {
  history.replaceState(null, "", "/account/plan?view=plans");
  show();
  expect(await screen.findAllByText(/^Price not set/)).toHaveLength(3);
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("changes the plan after a question that the address keeps", async () => {
  history.replaceState(null, "", "/account/plan?view=plans");
  let now = BILLING;
  const changePlan = vi.fn(async () => {
    now = { ...BILLING, plan: TEAM, status: "active", trial_ends_at: null };
    return now;
  });
  const { user } = show({ getBilling: async () => now, changePlan });
  await user.click(await screen.findByRole("button", { name: "Choose Team" }));
  const question = await screen.findByRole("alertdialog", { name: "Change to Team?" });
  expect(location.search).toContain("choose=team");
  expect(changePlan).not.toHaveBeenCalled();
  await user.click(within(question).getByRole("button", { name: "Change to Team" }));
  expect(await screen.findByText("You are on the Team plan now.")).toBeVisible();
  expect(changePlan).toHaveBeenCalledExactlyOnceWith("team");
  // The address follows a moment later, since nuqs collects its changes.
  await vi.waitFor(() => expect(location.search).not.toContain("choose"));
});

it("says why a change was refused", async () => {
  history.replaceState(null, "", "/account/plan?view=plans&choose=team");
  const { user } = show({
    changePlan: async () => {
      throw new ApiError("conflict", "Team is too small now.", 409);
    },
  });
  await user.click(await screen.findByRole("button", { name: "Change to Team" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Team is too small now.");
});

it("shows only the counts where there are no plans", async () => {
  const limits = { ...TRIAL.limits, seats: null };
  show({
    getBilling: async () => ({
      ...BILLING,
      plan: { ...TRIAL, key: "unlimited", name: "Self-hosted", limits },
      status: "active",
      trial_ends_at: null,
      usage: BILLING.usage.map((one) => ({ ...one, limit: null })),
      plans: [],
      provider: null,
    }),
  });
  expect(await screen.findByText(/nothing here is limited/)).toBeVisible();
  expect(screen.queryByRole("tab")).toBeNull();
  expect(screen.queryByRole("meter")).toBeNull();
});

it("is for admins only", async () => {
  const getBilling = vi.fn(async () => BILLING);
  show({ ...signedInAs("trader"), getBilling });
  expect(await screen.findByText("For admins only")).toBeVisible();
});
