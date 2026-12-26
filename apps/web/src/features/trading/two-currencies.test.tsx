import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import type { AccountSnapshot, LimitUse, OrderView } from "@/api/types";
import { toCsv } from "@/lib/csv";
import { makeAccount, makeQuote, renderPanel } from "@/test/render";
import { makeDollarAccount, TWO_MARKETS, US, US_POSITION } from "@/test/two-markets";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { AccountFigures } from "./account/account-figures";
import { ResetAccount } from "./account/reset-account";
import { MIXED_ORDER_COLUMNS, ORDER_COLUMNS } from "./orders/order-csv";
import { OrdersPanel } from "./orders/orders-panel";
import { PositionsPanel } from "./positions/positions-panel";
import { makeOrder, makePosition } from "./test-data";
import { draftFrom } from "./ticket/draft";
import { limitEffects } from "./ticket/limit-effects";
import { maxBuyQuantity, validate } from "./ticket/order-rules";
import { OrderTicketPanel } from "./ticket/order-ticket-panel";

beforeEach(() => {
  usePreferences.setState({ ...usePreferences.getInitialState(), symbol: US }, true);
  useIntents.setState({ ticket: null });
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: true,
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );
});

const close = makeQuote(US, 50, { is_close: true, time: Date.UTC(2026, 10, 25, 10) });
const usOrder = (extra: Partial<OrderView> = {}) =>
  makeOrder({ symbol: US, currency: "USD", price: "49.50", ...extra });
const methods = (account = makeDollarAccount()): Partial<HarnessApi> => ({
  getAccount: async () => account,
  getMarkets: async () => TWO_MARKETS,
  getOrders: async () => ({ orders: [], next_cursor: null }),
});
const symbols = () =>
  screen.getAllByRole("button", { name: /^(RELIANCE|HARBYLUX) N/ }).map((one) => one.textContent);
const figure = (name: string) =>
  screen.getByText(name, { selector: "dt" }).parentElement as HTMLElement;

// --- the rules behind the ticket: dollars pay for a US share, and the limits are in rupees ---

const check = (quantity: number, account: AccountSnapshot = makeDollarAccount()) =>
  validate(US, { ...draftFrom(null), quantity: String(quantity) }, account, 50).quantity;

it("pays for a US share from the dollars alone, and holds the limits against its rupees", () => {
  // The limit for one order is ₹2,00,000, which is $2,352.94 at ₹85.
  expect(check(47)).toBeUndefined();
  expect(check(48)).toBe(
    "This order is worth $2,400.00, about ₹2,04,000.00. The limit for one order is ₹2,00,000.00.",
  );
  const account = makeDollarAccount();
  const [rupees, dollars] = account.balances;
  if (!rupees || !dollars) throw new Error("two balances");
  const poor = { ...account, balances: [rupees, { ...dollars, cash: "100.00" }] };
  expect(check(3, poor)).toBe("This order needs $150.00. You have $100.00 free.");
  // Waiting rupee orders hold no dollars, and waiting dollar ones hold no rupees.
  const waiting = [makeOrder({ price: "9999.00", quantity: 90 }), usOrder({ quantity: 1 })];
  expect(check(1, { ...poor, orders: waiting })).toBeUndefined();
  expect(check(2, { ...poor, orders: waiting })).toMatch(/You have \$50\.50 free/);
});

it("offers as many US shares as the smallest of cash and limits allows", () => {
  expect(maxBuyQuantity(makeDollarAccount(), US, 50)).toBe(46);
  // A quarter of ₹18,50,000 is $5,441, and $500 of it is taken.
  const base = makeDollarAccount();
  const free = { ...base, limits: { ...base.limits, max_order_value: "9000000.00" } };
  expect(maxBuyQuantity(free, US, 50)).toBe(98);
  // An Indian share is paid in rupees, and the whole account counts for its limit.
  expect(maxBuyQuantity(free, "TCS", 100)).toBe(4601);
  // Before there is a rate the backend takes no order.
  expect(maxBuyQuantity(makeAccount(), US, 50)).toBe(0);
});

const gross: LimitUse = {
  name: "max_gross_exposure_pct",
  unit: "percent",
  limit: "100",
  used: "2.30",
  used_pct: 2,
  subject: null,
};

it("says what a US order does to the limits, in both currencies and by the backend's total", () => {
  const order = { symbol: US, side: "BUY", quantity: 20 } as const;
  const lines = limitEffects(order, makeDollarAccount(), { limits: [gross] }, 50, () => null);
  expect(lines.map(({ name, before, after, limit }) => [name, before, after, limit])).toEqual([
    ["Value of this order", null, "$1,000.00, about ₹85,000.00", "₹2,00,000.00"],
    // $500 and then $1,500 of ₹18,50,000.
    ["HARBYLUX NYSE, of equity", "2.30%", "6.89%", "25%"],
    ["All stocks, of equity", "2.30%", "6.89%", "100%"],
    ["Stocks held", "1", "1", "10"],
  ]);
  // Without a rate only what has no money in it can be told.
  expect(limitEffects(order, makeAccount(), undefined, 50, () => null)).toHaveLength(1);
});

// --- the ticket ---

it("shows the currency before the order is sent, and the rupees beside the dollars", async () => {
  const { user, tick } = renderPanel(<OrderTicketPanel />, { ...methods(), kind: "api" });
  await screen.findByRole("form", { name: "Paper order" });
  tick(close);
  expect(
    await screen.findByText(/^NYSE: Market closed, Thanksgiving Day.*No orders are taken today/),
  ).toBeVisible();
  expect(screen.getByText("Close of 25 Nov 2026")).toBeVisible();
  expect(screen.getByText(/^Waits for the next session's close/)).toBeVisible();

  await user.click(screen.getByRole("radio", { name: "LIMIT" }));
  expect(screen.getByRole("textbox", { name: /Limit price/ })).toHaveValue("50.00");
  expect(screen.getByText("$, steps of 0.01")).toBeVisible();
  expect(screen.getByText("Order value").nextSibling).toHaveTextContent("$50.00 ≈ ₹4,250");
  expect(screen.getByText("Free cash after").nextSibling).toHaveTextContent("$9,450.00");

  await user.click(screen.getByRole("button", { name: "Review order" }));
  const review = screen.getByRole("region", { name: "Review paper order" });
  expect(within(review).getByText("Paid in").nextSibling).toHaveTextContent("US Dollar (USD)");
  expect(within(review).getByText("Exchange").nextSibling).toHaveTextContent("NYSE");
  expect(within(review).getByText("Limit price").nextSibling).toHaveTextContent("$50.00");
  expect(within(review).getByText("Order value").nextSibling).toHaveTextContent("$50.00 ≈ ₹4,250");
});

it("names no currency and no market for an Indian share while there is only India", async () => {
  usePreferences.setState({ symbol: "RELIANCE" });
  const { user, tick } = renderPanel(<OrderTicketPanel />, methods(makeAccount()));
  await screen.findByRole("form", { name: "Paper order" });
  tick(makeQuote("RELIANCE", 100));
  await user.click(screen.getByRole("button", { name: "Review order" }));
  const review = screen.getByRole("region", { name: "Review paper order" });
  expect(within(review).queryByText("Paid in")).toBeNull();
  expect(review).not.toHaveTextContent(/\$|≈/);
});

// --- the account ---

it("shows the money of the market on screen, with rupees beside it, and the whole account", async () => {
  renderPanel(<AccountFigures />, methods());
  expect(await screen.findByText("Whole account")).toBeInTheDocument();
  expect(figure("Equity")).toHaveTextContent("$10,000 ≈ ₹8,50,000");
  expect(figure("Whole account")).toHaveTextContent("₹10,00,000 + $10,000 ≈ ₹18,50,000");
  expect(figure("Cash")).toHaveTextContent("$9,500 ≈ ₹8,07,500");
  expect(figure("Open P&L")).toHaveTextContent("$0.00 0.00%");
  // Of the whole account, as the backend worked it out.
  expect(figure("Exposure")).toHaveTextContent("2.30%");
});

it("shows the rupees while an Indian share is on screen", async () => {
  usePreferences.setState({ symbol: "TCS" });
  renderPanel(<AccountFigures />, methods());
  expect(await screen.findByText("Whole account")).toBeInTheDocument();
  expect(figure("Equity")).toHaveTextContent("Equity₹10,00,000");
  expect(figure("Cash")).toHaveTextContent("Cash₹10,00,000");
});

it("writes each position in its own currency, sorts them by rupees, and never adds the two", async () => {
  const account = makeDollarAccount({
    positions: [
      makePosition({ quantity: 100, average_price: "90", last_price: "100" }),
      US_POSITION,
    ],
  });
  const { user, tick } = renderPanel(<PositionsPanel />, methods(account));
  const us = await screen.findByRole("row", { name: /HARBYLUX NYSE/ });
  tick(makeQuote(US, 52, { is_close: true }));
  expect(within(us).getByText("+$20.00")).toBeVisible();
  expect(within(us).getByText("$520.00")).toBeVisible();
  expect(us).not.toHaveTextContent("₹");
  expect(screen.getByRole("row", { name: /RELIANCE NSE/ })).toHaveTextContent("+₹1,000.00");
  const [inRupees, inDollars] = screen
    .getAllByText("Unrealised P&L")
    .map((name) => name.closest("dl"));
  expect(inRupees).toHaveTextContent(/Indian Rupee \(INR\).*₹10,000.*\+₹1,000\.00/);
  expect(inDollars).toHaveTextContent(/US Dollar \(USD\).*\$520 ≈ ₹44,200.*\+\$20\.00/);

  // $500 is worth more than ₹10,000.
  await user.click(screen.getByRole("button", { name: /^Value/ }));
  await waitFor(() => expect(symbols()).toEqual(["HARBYLUX NYSE", "RELIANCE NSE"]));
});

it("writes each order in its own currency, on the screen and in the file", async () => {
  const orders = [
    usOrder({ id: "2", status: "COMPLETE", average_price: "49.40", charges: "0.35" }),
    makeOrder({ id: "1", status: "COMPLETE", average_price: "95", charges: "3.2" }),
  ];
  renderPanel(<OrdersPanel />, methods(makeDollarAccount({ orders })));
  const us = await screen.findByRole("row", { name: /HARBYLUX NYSE/ });
  expect(us).toHaveTextContent(/\$49\.50.*\$49\.40.*\$0\.35/);
  expect(us).not.toHaveTextContent("₹");
  const [title, first, second] = toCsv(MIXED_ORDER_COLUMNS, orders).trim().split(/\r?\n/);
  expect(title).toMatch(
    /Symbol,Exchange,Currency,.*Limit price,Trigger price,Average fill,Charges,/,
  );
  expect(first).toMatch(/HARBYLUX,NYSE,USD,.*49\.50,.*49\.40,0\.35/);
  expect(second).toMatch(/RELIANCE,NSE,INR,/);
  // With rupees alone the file is as it was.
  expect(toCsv(ORDER_COLUMNS, [])).toMatch(/Exchange,Side,.*Limit price \(INR\)/);
});

it("changes a waiting US order in cents", async () => {
  const order = usOrder({ id: "7", state: "ACCEPTED", price: "412.37" });
  const { user } = renderPanel(<OrdersPanel />, methods(makeDollarAccount({ orders: [order] })));
  await user.click(await screen.findByRole("button", { name: /^Change Buy 10 HARBYLUX NYSE/ }));
  expect(screen.getByRole("textbox", { name: /Limit price/ })).toHaveValue("412.37");
  expect(screen.getByText("$ a share")).toBeVisible();
});

it("starts again with rupees and dollars where the company has both", async () => {
  const resetAccount = vi.fn<HarnessApi["resetAccount"]>(async () => makeDollarAccount());
  const { user } = renderPanel(<ResetAccount />, {
    ...methods(),
    kind: "api",
    resetAccount,
  });
  await user.click(await screen.findByRole("button", { name: "Reset the practice account" }));
  const dollars = await screen.findByRole("textbox", { name: "Starting cash, in US dollars" });
  expect(dollars).toHaveValue("10000");
  await user.clear(dollars);
  await user.type(dollars, "1000001");
  await user.type(screen.getByRole("textbox", { name: /Reason/ }), "Again");
  await user.click(screen.getByRole("button", { name: "Reset account" }));
  expect(dollars).toHaveAccessibleDescription("Enter an amount from $0 to $1,000,000.");
  expect(resetAccount).not.toHaveBeenCalled();
  await user.clear(dollars);
  await user.type(dollars, "0");
  await user.click(screen.getByRole("button", { name: "Reset account" }));
  await waitFor(() =>
    expect(resetAccount).toHaveBeenCalledExactlyOnceWith("1000000", "Again", "0"),
  );
});
