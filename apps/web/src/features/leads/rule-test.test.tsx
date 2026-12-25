import { screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { testApi } from "@/api/sample/testing";
import type { Lead, LeadRuleReport, LeadRuleTest } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { LeadCard } from "./lead-card";

const lead = (...rules: string[]): Lead => ({
  instrument_id: "NSE:AAA",
  symbol: "AAA",
  name: "AAA Limited",
  rank: 1,
  rules,
  reasons: ["Closed over its highest price of the 20 days before."],
  against: ["It has already risen for several days."],
  close: "1250.50",
  invalid_below: "1175.25",
  sources: [],
});
const report: LeadRuleReport = {
  synthetic: false,
  first: "2023-01-02",
  last: "2026-12-22",
  days: 980,
  quiet_days: 400,
  stocks: 2100,
  charges: "NSE delivery charges as they were on each day.",
  needed: 100,
  cautions: ["Companies that left the exchange may be missing."],
  results: [
    {
      horizon: 5,
      leads: 1234,
      lead_days: 580,
      open: 3,
      without_result: 7,
      beat_average_pct: 47.5,
      mean_return_pct: 0.4,
      mean_average_pct: 0.65,
      difference_pct: -0.25,
      error_pct: 0.11,
    },
  ],
};
const test = (extra: Partial<LeadRuleTest> = {}): LeadRuleTest => ({
  id: "t1",
  rule: "breakout",
  state: "done",
  error: null,
  report,
  ...extra,
});
const show = (methods: Partial<HarnessApi>, ...rules: string[]) =>
  renderPanel(<LeadCard lead={lead(...rules)} day="2026-12-22" />, methods);
const press = /Test on past prices/;

it("tests nothing until the press, then shows the period, the count and the charges", async () => {
  const testLeadRule = vi.fn<HarnessApi["testLeadRule"]>(async () => test());
  const { user } = show({ testLeadRule }, "breakout");
  expect(testLeadRule).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: press }));
  const shown = await screen.findByRole("region", { name: "Breakout rule" });
  expect(await within(shown).findByText(/2 Jan 2023 to 22 Dec 2026/)).toHaveTextContent(
    "980 sessions, 400 of them without a lead, over 2,100 stocks",
  );
  expect(shown).toHaveTextContent("1,234 finished leads on 580 days, 3 not over");
  expect(shown).toHaveTextContent("Average difference-0.25% ± 0.11%");
  expect(shown).toHaveTextContent("Charges taken off: NSE delivery charges");
  expect(shown).toHaveTextContent("Companies that left the exchange may be missing.");
  expect(shown).not.toHaveTextContent(/proves nothing|Too few/);
  expect(testLeadRule).toHaveBeenCalledExactlyOnceWith("breakout");
});

it("follows a test that waits, without starting it again", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    const waiting = test({ state: "queued", report: null });
    const testLeadRule = vi.fn<HarnessApi["testLeadRule"]>(async () => waiting);
    const getLeadRuleTest = vi
      .fn<HarnessApi["getLeadRuleTest"]>()
      .mockResolvedValueOnce({ ...waiting, state: "running" })
      .mockResolvedValue(test());
    const { user } = show({ testLeadRule, getLeadRuleTest }, "breakout");
    await user.click(screen.getByRole("button", { name: press }));
    expect(await screen.findByText(/Waiting for its turn/)).toBeVisible();
    await vi.advanceTimersByTimeAsync(2100);
    expect(await screen.findByText(/Testing every past session/)).toBeVisible();
    await vi.advanceTimersByTimeAsync(2100);
    expect(await screen.findByText(/1,234 finished leads/)).toBeVisible();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(testLeadRule).toHaveBeenCalledOnce();
    expect(getLeadRuleTest).toHaveBeenCalledTimes(2);
  } finally {
    vi.useRealTimers();
  }
});

it("says why a test failed, and starts it again on a press", async () => {
  const testLeadRule = vi
    .fn<HarnessApi["testLeadRule"]>()
    .mockRejectedValueOnce(new ApiError("tool_error", "No company announcements are loaded."))
    .mockResolvedValueOnce(test({ state: "failed", error: "It took too long.", report: null }))
    .mockResolvedValueOnce(test());
  const { user } = show({ testLeadRule }, "announcement");
  await user.click(screen.getByRole("button", { name: press }));
  expect(await screen.findByText("No company announcements are loaded.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("It took too long.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText(/1,234 finished leads/)).toBeVisible();
});

it("says that sample prices prove nothing, and when there are too few results", async () => {
  const { user, container } = show(testApi(), "breakout", "announcement");
  await user.click(screen.getByRole("button", { name: press }));
  expect(await screen.findAllByText(/this proves nothing about the rule/)).toHaveLength(2);
  expect(screen.getAllByText("Sample data")).toHaveLength(2);
  expect(screen.getAllByText(/Too few results to judge: 73 of the 100/)).toHaveLength(4);
  expect(container).not.toHaveTextContent(/\b(buy|sell|bought|sold|target)\b/i);
});

it("offers no test of a rule it does not know, and none to a viewer", async () => {
  const { unmount } = show({}, "a_new_rule");
  expect(screen.queryByRole("button", { name: press })).not.toBeInTheDocument();
  unmount();
  show(signedInAs("viewer"), "breakout");
  expect(await screen.findByText(/Testing a rule needs a trader/)).toBeVisible();
  expect(screen.getByRole("button", { name: press })).toBeDisabled();
});
