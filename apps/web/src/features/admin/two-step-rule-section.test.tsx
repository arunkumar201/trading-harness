import { screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import type { TwoStepRules, User } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { TwoStepRuleSection } from ".";

const person = (name: string, role: User["role"], more: Partial<User> = {}): User => ({
  name,
  role,
  created_at: "2026-12-01T00:00:00Z",
  two_step: false,
  ...more,
});
const ASHA = person("asha", "admin", { two_step: true });
const PEOPLE = [
  ASHA,
  person("meera", "admin"),
  person("ravi", "viewer"),
  person("gone", "admin", { disabled: true }),
];

const show = (rules: TwoStepRules, methods: Partial<HarnessApi> = {}) =>
  renderPanel(<TwoStepRuleSection />, {
    ...signedInAs("admin"),
    listUsers: async () => PEOPLE,
    getTwoStepRules: async () => rules,
    ...methods,
  });
const choice = () => screen.findByRole("combobox", { name: "Must use it" });
const save = () => screen.getByRole("button", { name: "Save" });

it("says who has not set it up yet before the rule is saved", async () => {
  const setTwoStepRule = vi.fn(async (): Promise<TwoStepRules> => ({
    server: "nobody",
    company: "everyone",
  }));
  const { user } = show({ server: "nobody", company: "nobody" }, { setTwoStepRule });
  expect(await choice()).toHaveValue("nobody");
  expect(save()).toBeDisabled();
  await user.selectOptions(await choice(), "admins");
  expect(screen.getByText("Not set up yet: meera.")).toBeVisible();
  await user.selectOptions(await choice(), "everyone");
  expect(screen.getByText("Not set up yet: meera, ravi.")).toBeVisible();
  await user.click(save());
  expect(setTwoStepRule).toHaveBeenCalledExactlyOnceWith("everyone");
  expect(await choice()).toHaveValue("everyone");
  expect(save()).toBeDisabled();
});

it("offers nothing below the server's rule", async () => {
  show({ server: "admins", company: "nobody" });
  expect(await choice()).toHaveValue("admins");
  expect(screen.queryByRole("option", { name: /Nobody/ })).toBeNull();
  expect(await choice()).toHaveAccessibleDescription(/This server asks every admin/);
});

it("asks the admin to set it up first", async () => {
  const { user } = show(
    { server: "nobody", company: "nobody" },
    { listUsers: async () => [{ ...ASHA, two_step: false }] },
  );
  await user.selectOptions(await choice(), "admins");
  expect(screen.getByRole("link", { name: "set it up for your own account" })).toBeVisible();
  expect(save()).toBeDisabled();
});
