import { screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { Billing, PlatformPage } from "@/api/types";
import { renderPanel } from "@/test/render";

import { OrganisationsPage } from "./index";

const page = (seq: number, action: string, next: number | null): PlatformPage => ({
  entries: [
    { seq, at: "2026-12-24T05:00:00Z", actor: "session:asha:1a2b", action, organisation: "beta" },
  ],
  next,
});

it("shows an operator what was done to the organisations, older pages too", async () => {
  const listPlatformActivity = vi.fn(async (before: number | null) =>
    before === null ? page(9, "organisation.change", 9) : page(3, "organisation.add", null),
  );
  const { user } = renderPanel(<OrganisationsPage />, {
    getSession: async () => ({
      required: true,
      authenticated: true,
      role: "admin",
      operator: true,
    }),
    listOrganisations: async () => ({ organisations: [], why_no_more: null }),
    listPlatformActivity,
  });
  const list = within(await screen.findByRole("list", { name: "What was done to organisations" }));
  expect(list.getByRole("listitem")).toHaveTextContent(
    /Changed an organisation: beta.*asha, 24 Dec, 10:30/,
  );
  await user.click(screen.getByRole("button", { name: "Show older" }));
  expect(await list.findByText(/Added an organisation: beta/)).toBeVisible();
  expect(listPlatformActivity).toHaveBeenLastCalledWith(9, expect.anything());
  expect(screen.queryByRole("button", { name: "Show older" })).toBeNull();
});

it("shows a new plan in the list at once", async () => {
  const billing: Billing = {
    plan: {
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
    },
    status: "active",
    trial_ends_at: null,
    resets_on: "2027-01-01",
    usage: [],
    plans: [],
    provider: null,
  };
  let done = page(3, "organisation.add", null);
  const { user } = renderPanel(<OrganisationsPage />, {
    getSession: async () => ({
      required: true,
      authenticated: true,
      role: "admin",
      operator: true,
    }),
    listOrganisations: async () => ({
      organisations: [
        {
          slug: "beta",
          name: "Beta",
          created_at: "2026-12-24T00:00:00Z",
          suspended: false,
          closed_at: null,
          people: 2,
        },
      ],
      why_no_more: null,
    }),
    listPlatformActivity: async () => done,
    getCustomerPlan: async () => billing,
    setCustomerPlan: async () => {
      done = page(4, "organisation.plan", null);
      return billing;
    },
  });
  await user.click(await screen.findByRole("button", { name: "Plan and limits" }));
  await user.click(await screen.findByRole("button", { name: "Save" }));
  expect(await screen.findByText(/Set the plan or its limits/)).toBeInTheDocument();
});

const DAY = "2026-12-24T05:00:00Z";
const BETA = {
  slug: "beta-capital-ltd",
  name: "Beta Capital Ltd.",
  created_at: DAY,
  suspended: false,
  closed_at: null,
  people: 0,
};

it("takes the address from the name, then offers the link for the first admin", async () => {
  const addOrganisation = vi.fn(async () => BETA);
  const inviteAdmin = vi.fn(async () => ({
    id: "1",
    secret: "the-secret",
    expires_at: DAY,
    sent_to: null,
    mail_failed: false,
  }));
  const { user } = renderPanel(<OrganisationsPage />, {
    getSession: async () => ({
      required: true,
      authenticated: true,
      role: "admin",
      name: null,
      organisation: { slug: "default", name: "Ours" },
      operator: true,
      company: false,
      next: null,
      setup: null,
      seconds_left: 3600,
      idle_seconds_left: 3600,
    }),
    listOrganisations: async () => ({ organisations: [], why_no_more: null }),
    listPlatformActivity: async () => ({ entries: [], next: null }),
    addOrganisation,
    inviteAdmin,
  });
  await user.type(await screen.findByLabelText("Name"), "Beta Capital Ltd.");
  expect(screen.getByLabelText("End of its sign-in address")).toHaveValue("beta-capital-ltd");
  await user.click(screen.getByRole("button", { name: "Add the organisation" }));
  await user.click(await screen.findByRole("button", { name: "Make the link for its admin" }));
  expect(inviteAdmin).toHaveBeenCalledWith("beta-capital-ltd");
  expect(await screen.findByDisplayValue(/join#the-secret/)).toBeVisible();
});
