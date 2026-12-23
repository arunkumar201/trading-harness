import { screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it } from "vitest";

import type { HarnessApi } from "@/api/client";
import { useSession } from "@/api/queries";
import { createSampleApi } from "@/api/sample";
import type { OrderDraft, OrderView, Role } from "@/api/types";
import { AlertsPanel } from "@/features/alerts";
import { BacktestsPanel } from "@/features/backtests";
import { ChatPanel } from "@/features/chat";
import { DraftCard } from "@/features/chat/draft-card";
import { OrderTicketPanel, OrdersPanel, PositionsPanel } from "@/features/trading";
import { AccountStrip } from "@/features/trading/account/account-strip";
import { WatchlistPanel } from "@/features/watchlist";
import { makeAccount, renderPanel } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

const initial = usePreferences.getState();
beforeEach(() => usePreferences.setState({ watchlist: ["RELIANCE"], symbol: "RELIANCE" }));
afterEach(() => {
  usePreferences.setState(initial, true);
  useIntents.setState({ ticket: null });
});

const order: OrderView = {
  id: "o1",
  symbol: "TCS",
  side: "BUY",
  quantity: 3,
  filled_quantity: 0,
  order_type: "MARKET",
  status: "OPEN",
  price: null,
  trigger_price: null,
  average_price: null,
  charges: "0.00",
  reason: null,
  placed_at: "2026-12-22T09:00:00Z",
  filled_at: null,
};
const account = makeAccount({
  orders: [order],
  positions: [
    {
      symbol: "TCS",
      quantity: 3,
      average_price: "100.00",
      last_price: "100.00",
      market_value: "300.00",
      unrealised_pnl: "0.00",
      sellable_quantity: 3,
    },
  ],
});

/** As the workspace does: the panel comes once the page knows who is here. */
function AfterSession({ children }: { children: ReactNode }) {
  return useSession().isFetched ? children : null;
}

function as(role: Role, panel: ReactNode, methods: Partial<HarnessApi> = {}) {
  const sample = createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
  return renderPanel(<AfterSession>{panel}</AfterSession>, {
    ...sample,
    getAccount: async () => account,
    getSession: async () => ({ required: true, authenticated: true, role, name: "asha" }),
    ...methods,
  });
}

const stopped = (role: Role) =>
  as(
    role,
    <>
      <AccountStrip />
      <OrderTicketPanel />
    </>,
    { getAccount: async () => makeAccount({ kill_switch: { engaged: true, reason: "Halt." } }) },
  );
const button = (name: RegExp | string) => screen.queryByRole("button", { name });

it("lets a trader stop trading and only an admin allow it again", async () => {
  const running = as("trader", <AccountStrip />);
  expect(await screen.findByRole("button", { name: "Stop trading" })).toBeVisible();
  running.unmount();
  const view = stopped("trader");
  expect(await screen.findByText(/An admin can allow trading again/)).toBeVisible();
  expect(button("Allow trading again")).toBeNull();
  view.unmount();
  stopped("admin");
  expect(await screen.findByRole("button", { name: "Allow trading again" })).toBeVisible();
});

it("gives a viewer no order ticket", async () => {
  as("viewer", <OrderTicketPanel />);
  expect(await screen.findByText("You can look, but not trade")).toBeVisible();
  expect(screen.queryByRole("form", { name: "Paper order" })).toBeNull();
});

it("shows a viewer orders and shares without Cancel and Sell", async () => {
  const both = (
    <>
      <OrdersPanel />
      <PositionsPanel />
    </>
  );
  const view = as("viewer", both);
  expect(await screen.findAllByText(/TCS/)).not.toHaveLength(0);
  await screen.findByRole("table", { name: /Shares you hold/ });
  expect(button(/^(Cancel|Sell)/)).toBeNull();
  view.unmount();
  as("trader", both);
  expect(await screen.findByRole("button", { name: /^Cancel/ })).toBeVisible();
  expect(await screen.findByRole("button", { name: /^Sell/ })).toBeVisible();
});

it("takes Buy and Sell out of the watchlist's menu and keys for a viewer", async () => {
  const { user } = as("viewer", <WatchlistPanel />);
  const row = await screen.findByRole("button", { name: /^RELIANCE/ });
  row.focus();
  await user.keyboard("bs");
  expect(useIntents.getState().ticket).toBeNull();
  await user.click(screen.getByRole("button", { name: /^Actions for/ }));
  const menu = await screen.findByRole("menu");
  expect(within(menu).getByRole("menuitem", { name: "Remove" })).toBeVisible();
  expect(within(menu).queryByRole("menuitem", { name: /Buy|Sell/ })).toBeNull();
});

it("lets a viewer read the chat, backtests and alerts, but not add to them", async () => {
  const draft: OrderDraft = {
    id: "draft-1",
    ticket: {
      symbol: "TCS",
      side: "BUY",
      quantity: 1,
      order_type: "MARKET",
      price: null,
      trigger_price: null,
    },
    estimated_value: "100.00",
    estimated_charges: "1.00",
    expires_at: new Date(Date.now() + 60_000).toISOString(),
  };
  as(
    "viewer",
    <>
      <ChatPanel />
      <DraftCard draft={draft} />
      <BacktestsPanel />
      <AlertsPanel />
    </>,
  );
  expect(await screen.findByText(/open earlier chats, but not ask/)).toBeVisible();
  expect(screen.getByText(/open earlier runs, but not start one/)).toBeVisible();
  expect(await screen.findByText(/see the alerts, but can't change them/)).toBeVisible();
  expect(screen.queryByRole("textbox", { name: "Message" })).toBeNull();
  expect(button(/^(Confirm|Dismiss|Run backtest|Add alert|Pause|Delete)/)).toBeNull();
});
