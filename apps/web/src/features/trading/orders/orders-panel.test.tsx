import { act, screen, waitFor } from "@testing-library/react";
import { Toaster } from "sonner";
import { expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import { useAccount } from "@/api/queries";
import type { OrderView } from "@/api/types";
import { makeAccount, renderPanel } from "@/test/render";

import { makeOrder } from "../test-data";
import { OrdersPanel } from "./orders-panel";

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
  expect(rows[0]).toMatch(/10:30:00.*TCS.*Rejected.*Not enough cash\./);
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
