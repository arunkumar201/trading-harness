import { screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import type { LimitUse, RiskData } from "@/api/types";
import { renderPanel } from "@/test/render";

import { RiskPanel } from "./index";

const limit = (name: string, extra: Partial<LimitUse> = {}): LimitUse => ({
  name,
  unit: "percent",
  limit: "25",
  used: "0.00",
  used_pct: 0,
  subject: null,
  ...extra,
});

const makeRisk = (extra: Partial<RiskData> = {}): RiskData => ({
  limits_version: 3,
  limits: [
    limit("max_daily_loss", { unit: "inr", limit: "30000.00", used: "1234.50", used_pct: 4.1 }),
    limit("max_position_pct", { used: "21.25", used_pct: 85, subject: "BSE:TCS" }),
    limit("max_open_positions", { unit: "count", limit: "10", used: "10", used_pct: 100 }),
    limit("max_order_value", { unit: "inr", limit: "200000.00", used: null, used_pct: null }),
  ],
  exceptions: [],
  trading_state: "ACTIVE",
  trading_state_reason: null,
  synthetic: true,
  as_of: "2026-12-22",
  ...extra,
});

it("shows each limit with its use as a bar and a number, and the version", async () => {
  renderPanel(<RiskPanel />, { getRisk: async () => makeRisk() });
  const loss = await screen.findByRole("meter", { name: "Loss this session" });
  expect(loss).toHaveAttribute("aria-valuenow", "4.1");
  expect(loss).toHaveAttribute("aria-valuetext", "₹1,234.50 of ₹30,000.00");
  expect(loss.firstChild).toHaveStyle({ width: "4.1%" });
  expect(screen.getByText("4.10% used")).toBeVisible();
  expect(screen.getByText("₹1,234.50 of ₹30,000.00")).toBeVisible();
  expect(screen.getByText("Limits version 3")).toBeVisible();
  expect(screen.getByText("Trading is allowed")).toBeVisible();
  expect(screen.getByText("Paper money")).toBeVisible();
});

it("says in words when a limit is close or reached", async () => {
  renderPanel(<RiskPanel />, { getRisk: async () => makeRisk() });
  const items = within(await screen.findByRole("list", { name: "Limits in use" }));
  const [loss, stock, positions] = items.getAllByRole("listitem");
  expect(loss).not.toHaveTextContent(/limit/i);
  expect(stock).toHaveTextContent(/Largest stock: TCS BSE.*Close to the limit/);
  expect(positions).toHaveTextContent(/10 of 10.*Limit reached/);
});

it("lists limits on single orders without a bar", async () => {
  renderPanel(<RiskPanel />, { getRisk: async () => makeRisk() });
  expect(await screen.findByText("Value of one order")).toBeVisible();
  expect(screen.getByText("₹2,00,000.00")).toBeVisible();
  expect(screen.getAllByRole("meter")).toHaveLength(3);
});

it("shows a limit it has no words for, a stop with its reason, and stocks with own rules", async () => {
  renderPanel(<RiskPanel />, {
    getRisk: async () =>
      makeRisk({
        limits: [limit("max_open_risk", { unit: "inr", used: "5", used_pct: 150 })],
        exceptions: ["INFY", "BSE:TCS"],
        trading_state: "HALTED",
        trading_state_reason: "Lunch",
      }),
  });
  const meter = await screen.findByRole("meter", { name: "max open risk" });
  expect(meter).toHaveAttribute("aria-valuenow", "100");
  expect(screen.getByText("Trading is stopped")).toBeVisible();
  expect(screen.getByText("Lunch")).toBeVisible();
  expect(screen.getByText(/rules of their own: INFY, TCS BSE\./)).toBeVisible();
});

it("has loading, empty and error states", async () => {
  const getRisk = vi
    .fn<() => Promise<RiskData>>()
    .mockRejectedValueOnce(new ApiError("unavailable", "The account is being checked."))
    .mockResolvedValue(makeRisk({ limits: [] }));
  const { user } = renderPanel(<RiskPanel />, { getRisk });
  expect(screen.getByRole("status")).toHaveTextContent("Loading risk limits");
  expect(await screen.findByRole("alert")).toHaveTextContent("The account is being checked.");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("No risk limits to show")).toBeVisible();
});
