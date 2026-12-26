import { screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import type { Role } from "@/api/types";
import { OrdersPanel, OrderTicketPanel, TradingControls } from "@/features/trading";
import { makeOrder } from "@/features/trading/test-data";
import { BacktestsPanel } from "@/features/backtests";
import { ChatPanel, resetChat } from "@/features/chat";
import { DraftCard } from "@/features/chat/draft-card";
import { RiskPanel } from "@/features/risk";
import { makeAccount, renderPanel, signedInAs } from "@/test/render";

import { usePreferences } from "./preferences";
import { Workspace } from "./workspace";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

// The whole workspace, and a panel whose code loads when it opens. A busy machine needs more than a second.
const SLOW = { timeout: 10_000 };

const as = (role: Role): HarnessApi => ({
  ...createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 }),
  ...signedInAs(role),
});
const account = (engaged: boolean) => async () =>
  makeAccount({
    orders: [makeOrder({ status: "OPEN" })],
    trading_state: engaged ? "HALTED" : "ACTIVE",
    kill_switch: { engaged, reason: null },
  });

beforeEach(() => {
  resetChat();
  usePreferences.setState(usePreferences.getInitialState(), true);
});

it("lets a viewer look and says why the rest is off", async () => {
  const methods = { ...as("viewer"), getAccount: account(false), setKillSwitch: vi.fn() };
  const { user } = renderPanel(
    <>
      <TradingControls />
      <OrderTicketPanel />
      <OrdersPanel />
      <BacktestsPanel />
      <ChatPanel />
    </>,
    methods,
  );
  expect(
    await screen.findByText(/^Placing orders needs a trader\. You are.* a viewer\.$/),
  ).toBeVisible();
  expect(await screen.findByRole("button", { name: "Review order" })).toBeDisabled();
  expect(screen.getByRole("textbox", { name: "Quantity" })).toBeDisabled();

  const stop = await screen.findByRole("button", { name: "Stop trading" });
  expect(stop).toHaveAttribute("aria-disabled", "true");
  expect(stop).toHaveAccessibleDescription(/Stopping trading needs a trader/);
  await user.click(stop);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(methods.setKillSwitch).not.toHaveBeenCalled();

  expect(screen.queryByRole("button", { name: /^Cancel/ })).toBeNull();
  expect(screen.getByText(/^Cancelling orders needs a trader/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Run backtest" })).toBeDisabled();
  expect(screen.getByText(/^Running a backtest needs a trader/)).toBeVisible();
  expect(screen.queryByRole("textbox", { name: "Message" })).toBeNull();
  expect(screen.getByText(/^Asking in the chat needs a trader/)).toBeVisible();
  expect(screen.getByRole("button", { name: "History" })).toBeEnabled();
});

it("shows a viewer an open draft without a way to confirm it", async () => {
  const draft = {
    id: "d1",
    ticket: {
      symbol: "TCS",
      side: "BUY",
      quantity: 10,
      order_type: "MARKET",
      price: null,
      trigger_price: null,
    },
    currency: "INR",
    estimated_value: "35000",
    estimated_charges: "41.65",
    draft_hash: "h1",
    expires_at: new Date(Date.now() + 60_000).toISOString(),
  } as const;
  renderPanel(<DraftCard draft={draft} synthetic />, as("viewer"));
  expect(await screen.findByText(/^Confirming or dismissing a draft needs a trader/)).toBeVisible();
  expect(screen.queryByRole("button")).toBeNull();
});

it("lets a trader trade and stop, but not start again", async () => {
  const first = renderPanel(
    <>
      <TradingControls />
      <OrderTicketPanel />
      <OrdersPanel />
      <BacktestsPanel />
      <ChatPanel />
    </>,
    { ...as("trader"), getAccount: account(false) },
  );
  expect(await screen.findByRole("button", { name: "Stop trading" })).not.toHaveAttribute(
    "aria-disabled",
  );
  expect(await screen.findByRole("button", { name: "Review order" })).toBeEnabled();
  expect(screen.getByRole("button", { name: /^Cancel Buy/ })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Run backtest" })).toBeEnabled();
  expect(screen.getByRole("textbox", { name: "Message" })).toBeEnabled();
  expect(screen.queryByText(/You are signed in as a/)).toBeNull();
  first.unmount();

  renderPanel(
    <>
      <TradingControls />
      <OrderTicketPanel />
    </>,
    { ...as("trader"), getAccount: account(true) },
  );
  const allow = await screen.findByRole("button", { name: "Allow trading again" });
  await waitFor(() =>
    expect(
      allow.isConnected ? allow : screen.getByRole("button", { name: "Allow trading again" }),
    ).toHaveAccessibleDescription(/needs an admin\. You are signed in as a trader/),
  );
});

it.each([
  ["viewer", /Changing limits needs an admin/],
  ["admin", /Change them under Admin/],
] as const)("tells a %s about changing limits", async (role, words) => {
  renderPanel(<RiskPanel />, as(role));
  expect(await screen.findByText(words)).toBeInTheDocument();
});

it("shows the role, and the admin panel to an admin only", async () => {
  // The browser may remember the tab from someone who was an admin.
  usePreferences.setState({ dockTab: "admin" });
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );
  const listUsers = vi.fn(async () => []);
  const first = renderPanel(<Workspace onSignedOut={() => {}} />, { ...as("trader"), listUsers });
  expect(await screen.findByText("asha, trader", {}, SLOW)).toBeVisible();
  expect(screen.queryByRole("tab", { name: "Admin" })).toBeNull();
  expect(screen.getByRole("tab", { name: "Positions" })).toHaveAttribute("aria-selected", "true");
  expect(listUsers).not.toHaveBeenCalled();
  first.unmount();

  renderPanel(<Workspace onSignedOut={() => {}} />, { ...as("admin"), listUsers });
  expect(await screen.findByText("asha, admin", {}, SLOW)).toBeVisible();
  expect(screen.getByRole("tab", { name: "Admin" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByText("No users yet", {}, SLOW)).toBeVisible();
}, 15_000);

it("holds nothing back in the sample, which has no roles", async () => {
  renderPanel(
    <>
      <TradingControls />
      <OrderTicketPanel />
    </>,
    createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 }),
  );
  expect(await screen.findByRole("button", { name: "Review order" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Stop trading" })).not.toHaveAttribute("aria-disabled");
  expect(screen.queryByText(/signed in as/i)).toBeNull();
});
