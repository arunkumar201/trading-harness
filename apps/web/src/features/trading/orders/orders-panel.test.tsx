import { act, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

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
    trigger_price: 90,
  }),
  makeOrder({ id: "1", symbol: "ITC", status: "COMPLETE", average_price: 95, charges: 3.2 }),
];

it("shows orders in the order they come, with words for the status and the reason", async () => {
  renderPanel(<OrdersPanel />, { getAccount: async () => makeAccount({ orders: ORDERS }) });
  const rows = (await screen.findAllByRole("row")).slice(1).map((row) => row.textContent);
  expect(rows).toHaveLength(3);
  expect(rows[0]).toMatch(/10:30:00.*TCS.*Rejected.*Not enough cash\./);
  expect(rows[1]).toMatch(/INFY.*90\.00 trigger.*Waiting/);
  expect(rows[2]).toMatch(/ITC.*95\.00.*₹3\.20.*Filled/);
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

it("has an empty state", async () => {
  const { user } = renderPanel(<OrdersPanel />, { getAccount: async () => makeAccount() });
  expect(await screen.findByText("No orders yet")).toBeVisible();
  await user.click(screen.getByRole("radio", { name: "Waiting 0" }));
  expect(screen.getByText("No orders are waiting")).toBeVisible();
});
