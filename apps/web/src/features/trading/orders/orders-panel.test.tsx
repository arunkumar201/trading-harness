import type { ReactNode } from "react";
import { act, screen, waitFor, within } from "@testing-library/react";
import { Toaster } from "sonner";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { useAccount } from "@/api/queries";
import type { OrderView } from "@/api/types";
import { makeAccount, renderPanel as render } from "@/test/render";

import { makeOrder, makePosition } from "../test-data";
import { OrdersPanel } from "./orders-panel";

/** With a history that has nothing more than the account, unless the test gives one. */
const renderPanel = (ui: ReactNode, methods: Partial<HarnessApi> = {}) =>
  render(ui, { getOrders: async () => ({ orders: [], next_cursor: null }), ...methods });

const ORDERS = [
  makeOrder({ id: "3", symbol: "TCS", status: "REJECTED", reason: "Not enough cash." }),
  makeOrder({
    id: "2",
    symbol: "INFY",
    status: "OPEN",
    order_type: "SL-M",
    price: null,
    trigger_price: "90",
  }),
  makeOrder({ id: "1", symbol: "ITC", status: "COMPLETE", average_price: "95", charges: "3.2" }),
];

it("shows orders in the order they come, with words for the status and the reason", async () => {
  renderPanel(<OrdersPanel />, { getAccount: async () => makeAccount({ orders: ORDERS }) });
  const rows = (await screen.findAllByRole("row")).slice(1).map((row) => row.textContent);
  expect(rows).toHaveLength(3);
  expect(rows[0]).toMatch(/22 Dec, 10:30.*TCS.*Rejected.*Not enough cash\./);
  expect(rows[1]).toMatch(/INFY.*90\.00 trigger.*Waiting/);
  expect(rows[2]).toMatch(/ITC.*95\.00.*₹3\.20.*Filled/);
});

it("does not pass an order with no proven outcome for a waiting one", async () => {
  const orders = [
    makeOrder({ id: "3", symbol: "TCS", state: "UNKNOWN" }),
    makeOrder({ id: "2", symbol: "INFY", state: "CANCEL_PENDING" }),
    makeOrder({ id: "1", symbol: "ITC", state: "EXPIRED", status: "CANCELLED" }),
    makeOrder({ id: "0", symbol: "SBIN", state: "ACCEPTED" }),
  ];
  renderPanel(<OrdersPanel />, { getAccount: async () => makeAccount({ orders }) });
  expect(await screen.findByRole("row", { name: /TCS.*Not confirmed/ })).toBeVisible();
  expect(screen.getByRole("row", { name: /INFY.*Cancelling/ })).toBeVisible();
  expect(screen.getByRole("row", { name: /ITC.*Expired/ })).toBeVisible();
  // The first can't be cancelled, and the second already is being cancelled.
  expect(screen.getAllByRole("button", { name: /^Cancel/ })).toHaveLength(1);
  expect(screen.getByRole("button", { name: "Cancel Buy 10 SBIN" })).toBeVisible();
});

const WAITING = makeOrder({
  id: "7",
  symbol: "SBIN",
  state: "ACCEPTED",
  order_type: "SL",
  price: "99",
  trigger_price: "98",
});

async function openChange(methods: Partial<HarnessApi>, order = WAITING) {
  const view = renderPanel(<OrdersPanel />, {
    getAccount: async () => makeAccount({ orders: [order] }),
    ...methods,
  });
  await view.user.click(await screen.findByRole("button", { name: "Change Buy 10 SBIN" }));
  const form = within(await screen.findByRole("dialog", { name: "Change Buy 10 SBIN" }));
  return { ...view, form };
}

it("changes a waiting order in one step and sends only what is different", async () => {
  const modifyOrder = vi.fn(async () => ({ ...WAITING, quantity: 12 }));
  const cancelOrder = vi.fn();
  const { user, form } = await openChange({ modifyOrder, cancelOrder });
  expect(form.getByRole("textbox", { name: "Trigger price" })).toHaveValue("98.00");
  expect(form.getByRole("textbox", { name: "Limit price" })).toHaveValue("99.00");
  await user.clear(form.getByRole("textbox", { name: "Quantity" }));
  await user.type(form.getByRole("textbox", { name: "Quantity" }), "12");
  await user.click(form.getByRole("button", { name: "Change order" }));
  expect(modifyOrder).toHaveBeenCalledExactlyOnceWith("7", { quantity: 12 });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(cancelOrder).not.toHaveBeenCalled();
});

it("says why an order was not changed, and keeps what was typed", async () => {
  const why = "It would be 30% of the account. The order waits as it was.";
  const modifyOrder = vi.fn().mockRejectedValue(new ApiError("conflict", why, 409));
  const { user, form } = await openChange({ modifyOrder });
  const price = form.getByRole("textbox", { name: "Limit price" });
  await user.clear(price);
  await user.type(price, "97");
  await user.click(form.getByRole("button", { name: "Change order" }));
  expect(form.getByRole("alert")).toHaveTextContent(/limit price must be the same/);
  expect(modifyOrder).not.toHaveBeenCalled();
  await user.clear(price);
  await user.type(price, "98.5");
  await user.click(form.getByRole("button", { name: "Change order" }));
  expect(await form.findByText(why)).toBeVisible();
  expect(modifyOrder).toHaveBeenCalledExactlyOnceWith("7", { price: "98.5" });
  expect(price).toHaveValue("98.5");
});

it("does not count a waiting sell against its own change", async () => {
  const order = makeOrder({ id: "7", symbol: "SBIN", side: "SELL", price: "120" });
  const modifyOrder = vi.fn(async () => order);
  const { user } = renderPanel(<OrdersPanel />, {
    getAccount: async () =>
      makeAccount({
        orders: [order],
        positions: [makePosition({ symbol: "SBIN", quantity: 12, sellable_quantity: 2 })],
      }),
    modifyOrder,
  });
  await user.click(await screen.findByRole("button", { name: "Change Sell 10 SBIN" }));
  const raise = screen.getByRole("button", { name: "Raise quantity" });
  await user.click(raise);
  await user.click(raise);
  await user.click(raise);
  await user.click(screen.getByRole("button", { name: "Change order" }));
  expect(screen.getByRole("alert")).toHaveTextContent(/You hold 12/);
  await user.click(screen.getByRole("button", { name: "Lower quantity" }));
  await user.click(screen.getByRole("button", { name: "Change order" }));
  expect(modifyOrder).toHaveBeenCalledExactlyOnceWith("7", { quantity: 12 });
});

it("says when the account was reset", async () => {
  renderPanel(<OrdersPanel />, {
    getAccount: async () => makeAccount({ reset_at: "2026-12-22T05:00:00Z" }),
  });
  expect(await screen.findByText(/The account was reset on 22 Dec, 10:30/)).toBeVisible();
});

it("filters", async () => {
  const { user } = renderPanel(<OrdersPanel />, {
    getAccount: async () => makeAccount({ orders: ORDERS }),
  });
  await user.click(await screen.findByRole("radio", { name: "Waiting 1" }));
  expect(screen.getAllByRole("row")).toHaveLength(2);
  expect(screen.getByText("INFY")).toBeVisible();
  await user.click(screen.getByRole("radio", { name: "Done 2" }));
  expect(screen.queryByText("INFY")).toBeNull();
});

it("names the exchange of each order", async () => {
  renderPanel(<OrdersPanel />, {
    getAccount: async () =>
      makeAccount({ orders: [makeOrder({ id: "2", symbol: "BSE:RELIANCE" }), makeOrder()] }),
  });
  expect(await screen.findByRole("row", { name: /RELIANCE BSE/ })).toBeVisible();
  expect(screen.getByRole("row", { name: /RELIANCE NSE/ })).toBeVisible();
  expect(screen.getByRole("button", { name: "Cancel Buy 10 RELIANCE BSE" })).toBeVisible();
});

it("cancels a waiting order once and shows that it is under way", async () => {
  let answer: ((order: OrderView) => void) | undefined;
  const cancelOrder = vi.fn(() => new Promise<OrderView>((resolve) => (answer = resolve)));
  const { user } = renderPanel(<OrdersPanel />, {
    getAccount: async () => makeAccount({ orders: ORDERS }),
    cancelOrder,
  });
  await user.click(await screen.findByRole("button", { name: "Cancel Buy 10 INFY" }));
  const pending = await screen.findByRole("button", { name: "Cancelling Buy 10 INFY" });
  expect(pending).toBeDisabled();
  expect(cancelOrder).toHaveBeenCalledExactlyOnceWith("2");
  await act(async () => answer?.(makeOrder({ id: "2", status: "CANCELLED" })));
  await waitFor(() => expect(screen.queryByText("Cancelling")).toBeNull());
});

function WithRefresh() {
  const { refetch } = useAccount();
  return (
    <>
      <OrdersPanel />
      <button onClick={() => void refetch()}>Look again</button>
      <Toaster />
    </>
  );
}

it("says so when an order fills while it is being cancelled", async () => {
  let status: OrderView["status"] = "OPEN";
  let refuse: ((error: Error) => void) | undefined;
  const { user } = renderPanel(<WithRefresh />, {
    getAccount: async () => makeAccount({ orders: [makeOrder({ status })] }),
    cancelOrder: () => new Promise((_, reject) => (refuse = reject)),
  });
  await user.click(await screen.findByRole("button", { name: "Cancel Buy 10 RELIANCE" }));
  status = "COMPLETE";
  await user.click(screen.getByText("Look again"));
  await screen.findByText("Filled");
  await act(async () => refuse?.(new ApiError("order_not_open", "It is no longer waiting.", 409)));
  expect(await screen.findByText("Could not cancel Buy 10 RELIANCE")).toBeInTheDocument();
});

it("has an empty state", async () => {
  const { user } = renderPanel(<OrdersPanel />, { getAccount: async () => makeAccount() });
  expect(await screen.findByText("No orders yet")).toBeVisible();
  await user.click(screen.getByRole("radio", { name: "Waiting 0" }));
  expect(screen.getByText("No orders are waiting")).toBeVisible();
});

it("draws only the rows in view of a long list", async () => {
  // jsdom has no layout, and the list draws only what fits.
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  const orders = Array.from({ length: 500 }, (_, i) => makeOrder({ id: String(i) }));
  renderPanel(<OrdersPanel />, { getAccount: async () => makeAccount({ orders }) });
  expect(await screen.findByRole("table")).toHaveAttribute("aria-rowcount", "501");
  await waitFor(() => expect(screen.getAllByRole("row").length).toBeGreaterThan(2));
  expect(screen.getAllByRole("row").length).toBeLessThan(40);
});

const at = (minute: number) => new Date(Date.UTC(2026, 11, 22, 5, minute)).toISOString();

it("shows older orders page by page, and never one of them twice", async () => {
  const history = Array.from({ length: 70 }, (_, i) =>
    makeOrder({ id: `h${i}`, status: "COMPLETE", placed_at: at(-i) }),
  );
  // The account knows of a fill that the page was read too early for.
  const live = history.slice(0, 30);
  const stale = history.map((order, i) =>
    i === 0 ? { ...order, status: "OPEN" as const } : order,
  );
  const getOrders = vi.fn<HarnessApi["getOrders"]>(async (cursor) =>
    cursor === null
      ? { orders: stale.slice(0, 40), next_cursor: "h39" }
      : { orders: stale.slice(39), next_cursor: null },
  );
  const { user } = renderPanel(<OrdersPanel />, {
    getAccount: async () => makeAccount({ orders: live }),
    getOrders,
  });
  expect(await screen.findByRole("radio", { name: "All 40+" })).toBeVisible();
  expect(screen.getByRole("radio", { name: "Waiting 0" })).toBeVisible();
  expect(screen.getByText("The newest 40 orders are here.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Show older orders" }));
  expect(await screen.findByRole("radio", { name: "All 70" })).toBeVisible();
  expect(getOrders).toHaveBeenLastCalledWith("h39", expect.anything());
  expect(screen.getAllByRole("row")).toHaveLength(71);
  expect(screen.queryByRole("button", { name: "Show older orders" })).toBeNull();
});

it("keeps the newest orders when the older ones don't load, and tries again", async () => {
  const getOrders = vi
    .fn<HarnessApi["getOrders"]>()
    .mockRejectedValueOnce(new ApiError("down", "The backend is down."))
    .mockResolvedValue({ orders: [], next_cursor: null });
  const { user } = renderPanel(<OrdersPanel />, {
    getAccount: async () => makeAccount({ orders: ORDERS }),
    getOrders,
  });
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Older orders did not load. The backend is down.",
  );
  expect(screen.getAllByRole("row")).toHaveLength(4);
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});

it("says when the backend will try a waiting order, and keeps the filter in the address", async () => {
  const { user } = renderPanel(<OrdersPanel />, {
    kind: "api",
    getAccount: async () => makeAccount({ orders: ORDERS }),
  });
  await user.click(await screen.findByRole("radio", { name: "Waiting 1" }));
  expect(screen.getByRole("row", { name: /INFY.*Tried at the next close/ })).toBeVisible();
  await waitFor(() => expect(location.search).toContain("orders=waiting"));
  await user.click(screen.getByRole("radio", { name: "All 3" }));
  await waitFor(() => expect(location.search).not.toContain("orders"));
});

it("marks an order that filled in a practice session as sample", async () => {
  const filled = makeOrder({
    status: "COMPLETE",
    filled_quantity: 10,
    average_price: "95.05",
    fills_in: "PRACTICE",
    fills_on: "2026-12-24",
    synthetic: true,
  });
  renderPanel(<OrdersPanel />, {
    kind: "api",
    getAccount: async () => makeAccount({ orders: [filled] }),
  });
  expect(
    await screen.findByRole("row", { name: /Filled.*Sample practice session of 24 Dec 2026/ }),
  ).toBeVisible();
});
