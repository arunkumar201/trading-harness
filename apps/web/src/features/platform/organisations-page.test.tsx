import { screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { renderPanel } from "@/test/render";

import { OrganisationsPage } from "./organisations-page";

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
