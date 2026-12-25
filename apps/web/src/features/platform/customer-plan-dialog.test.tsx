import { screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { Billing, Customer, Plan } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { CustomerPlanDialog } from "./customer-plan-dialog";

const TEAM: Plan = {
  key: "team",
  name: "Team",
  about: "For one desk.",
  limits: {
    seats: 10,
    alerts: 100,
    assistant_messages: 2000,
    research_runs: 100,
    backtests: 300,
    ai_cost: 50_000_000,
  },
  price: null,
  trial_days: null,
};
const BILLING: Billing = {
  plan: TEAM,
  status: "active",
  trial_ends_at: null,
  resets_on: "2027-01-01",
  usage: [
    { meter: "seats", used: 2, limit: 10, own_limit: false, monthly: false },
    { meter: "ai_cost", used: 1_000_000, limit: 50_000_000, own_limit: false, monthly: true },
  ],
  plans: [TEAM],
  provider: { name: "Sample billing", sample: true },
};
const BETA: Customer = {
  slug: "beta",
  name: "Beta",
  created_at: "2026-12-24T00:00:00Z",
  suspended: false,
  closed_at: null,
  people: 2,
};

it("sends an AI budget in dollars as the backend counts it", async () => {
  const setCustomerPlan = vi.fn(async () => BILLING);
  const { user } = renderPanel(<CustomerPlanDialog customer={BETA} onClose={() => {}} />, {
    ...signedInAs("admin"),
    getCustomerPlan: async () => BILLING,
    setCustomerPlan,
  });
  const form = within(await screen.findByRole("form", { name: "Plan and limits" }));
  await user.click(form.getByRole("combobox", { name: "AI budget" }));
  await user.click(screen.getByRole("option", { name: "A limit of its own" }));
  const budget = form.getByLabelText("AI budget for each month, in US dollars");
  await user.clear(budget);
  await user.click(form.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("give a number");
  expect(setCustomerPlan).not.toHaveBeenCalled();
  await user.type(budget, "7.5");
  await user.click(form.getByRole("combobox", { name: "People with an account" }));
  await user.click(screen.getByRole("option", { name: "No limit" }));
  await user.click(form.getByRole("button", { name: "Save" }));
  expect(setCustomerPlan).toHaveBeenCalledExactlyOnceWith("beta", {
    limits: { ai_cost: 7_500_000, seats: null },
  });
  expect(await screen.findByText(/^Saved/)).toBeVisible();
});
