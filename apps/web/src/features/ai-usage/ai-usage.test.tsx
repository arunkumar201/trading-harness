import { screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { AiUsage } from "@/api/types";
import { AdminPanel } from "@/features/admin";
import { renderPanel, signedInAsOperator } from "@/test/render";

const row = { owner: "o1", name: "asha", failed: 0, input_tokens: 900, output_tokens: 100 };
const USAGE: AiUsage = {
  model: "gemini",
  input_usd_per_million: 2,
  output_usd_per_million: 12,
  days: 30,
  features: [
    {
      feature: "chat",
      integration: "ai_chat",
      title: "AI chat",
      state: "live",
      month_usd: 12.5,
      monthly_cap_usd: 50,
      daily_cap_usd_per_person: 2,
    },
  ],
  budget_used_usd: 13.25,
  budget_usd: 20,
  rows: [
    { ...row, day: "2026-12-24", feature: "chat", calls: 3, cost_usd: 0.5 },
    { ...row, day: "2026-12-24", feature: "committee", calls: 9, cost_usd: 0.25 },
    { ...row, name: "ben", day: "2026-12-23", feature: "chat", calls: 1, failed: 1, cost_usd: 2 },
  ],
};

beforeEach(() => window.history.replaceState(null, "", "/?admin_view=ai"));

it("adds the cost up by day and by person, beside the caps", async () => {
  const getAiUsage = vi.fn(async () => USAGE);
  const { user } = renderPanel(<AdminPanel />, {
    ...signedInAsOperator(),
    listUsers: async () => [],
    getAiUsage,
  });
  expect(await screen.findByRole("heading", { name: "$2.75 in 30 days" })).toBeVisible();
  expect(screen.getByRole("article", { name: "AI chat" })).toHaveTextContent(
    "$12.50 of $50.00 this month",
  );
  expect(screen.getByRole("article", { name: "AI budget of the workspace" })).toHaveTextContent(
    "$13.25 of $20.00 this month",
  );
  const people = within(screen.getByRole("table", { name: "By person" })).getAllByRole("row");
  expect(people.slice(1).map((line) => line.textContent)).toEqual([
    "benChat111,000$2.00",
    "ashaChat, Committee1202,000$0.75",
  ]);
  const days = within(screen.getByRole("table", { name: "By day, UTC" })).getAllByRole("row");
  expect(days[1]).toHaveTextContent("24 Dec 2026");

  await user.click(screen.getByRole("radio", { name: "7 days" }));
  expect(getAiUsage).toHaveBeenLastCalledWith(7, expect.anything());
  expect(window.location.search).toContain("ai_days=7");
});

it("says so when no model was called", async () => {
  renderPanel(<AdminPanel />, {
    ...signedInAsOperator(),
    listUsers: async () => [],
    getAiUsage: async () => ({ ...USAGE, rows: [] }),
  });
  expect(await screen.findByText(/No AI model was called in this time/)).toBeVisible();
});
