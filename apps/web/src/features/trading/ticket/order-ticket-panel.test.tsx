import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { useAccount } from "@/api/queries";
import type { AccountSnapshot, OrderTicket, OrderView } from "@/api/types";
import { makeAccount, makeQuote, renderPanel } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { filled, makeOrder, makePosition } from "../test-data";
import { OrderTicketPanel } from "./order-ticket-panel";

const answerFilled = async (ticket: OrderTicket) => filled(ticket);

async function setup(
  account: Partial<AccountSnapshot> = {},
  placeOrder: HarnessApi["placeOrder"] = answerFilled,
) {
  const place = vi.fn(placeOrder);
  const view = renderPanel(<OrderTicketPanel />, {
    getAccount: async () => makeAccount(account),
    placeOrder: place,
  });
  view.tick(makeQuote("RELIANCE", 100));
  await screen.findByRole("form", { name: "Paper order" });
  return { ...view, place };
}

const field = (name: string) => screen.getByRole("textbox", { name });
const button = (name: string | RegExp) => screen.getByRole("button", { name });

beforeEach(() => {
  usePreferences.setState({ symbol: "RELIANCE" });
  useIntents.setState({ ticket: null });
});

describe("placing", () => {
  it("reviews first, then places with Enter", async () => {
    const { user, place } = await setup();
    expect(screen.getByRole("form", { name: "Paper order" })).toBeVisible();

    await user.clear(field("Quantity"));
    await user.type(field("Quantity"), "10{Enter}");
    expect(place).not.toHaveBeenCalled();
    expect(button("Buy 10 RELIANCE")).toHaveFocus();

    await user.keyboard("{Enter}");
    expect(await screen.findByText("Filled: Buy 10 RELIANCE")).toBeVisible();
    expect(place).toHaveBeenCalledExactlyOnceWith({
      symbol: "RELIANCE",
      side: "BUY",
      quantity: 10,
      order_type: "MARKET",
      price: null,
      trigger_price: null,
      client_order_id: expect.stringMatching(/^[0-9a-f-]{36}$/),
    });
    expect(field("Quantity")).toHaveFocus();
  });

  it("shows the exchange before the order goes, and sends it there", async () => {
    usePreferences.setState({ symbol: "BSE:RELIANCE" });
    const { user, place, tick } = await setup();
    tick(makeQuote("BSE:RELIANCE", 101));
    expect(screen.getByRole("heading", { name: "RELIANCE BSE" })).toBeVisible();
    await user.click(button("Review order"));
    const review = screen.getByRole("region", { name: "Review paper order" });
    expect(within(review).getByText("Exchange").nextSibling).toHaveTextContent("BSE");
    await user.click(button("Buy 1 RELIANCE BSE"));
    expect(await screen.findByText("Filled: Buy 1 RELIANCE BSE")).toBeVisible();
    expect(place).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ symbol: "BSE:RELIANCE" }),
    );
  });

  it("goes back with Escape and places nothing", async () => {
    const { user, place } = await setup();
    await user.click(button("Review order"));
    await user.keyboard("{Escape}");
    expect(field("Quantity")).toHaveFocus();
    expect(place).not.toHaveBeenCalled();
  });

  it("does not place on a double click or on Enter held down", async () => {
    const { user, place } = await setup();
    await user.click(button("Review order"));
    const send = button("Buy 1 RELIANCE");
    fireEvent.click(send, { detail: 2 });
    expect(fireEvent.keyDown(send, { key: "Enter", repeat: true })).toBe(false);
    expect(place).not.toHaveBeenCalled();
  });

  it("sends once when the button is pressed twice", async () => {
    let answer: ((order: OrderView) => void) | undefined;
    const { user, place } = await setup({}, () => new Promise((resolve) => (answer = resolve)));
    await user.click(button("Review order"));
    const send = button("Buy 1 RELIANCE");
    act(() => {
      send.click();
      send.click();
    });
    await waitFor(() => expect(button("Sending paper order")).toHaveAttribute("aria-disabled"));
    await user.click(button("Sending paper order"));
    expect(place).toHaveBeenCalledOnce();
    await act(async () => answer?.(makeOrder()));
    expect(await screen.findByText("Waiting: Buy 10 RELIANCE")).toBeVisible();
  });

  it("uses the same id again when no answer came, also after going back", async () => {
    let calls = 0;
    const { user, place } = await setup({}, async (ticket) => {
      calls += 1;
      if (calls < 3) throw new ApiError("network", "The backend can't be reached.");
      return filled(ticket);
    });
    await user.click(button("Review order"));
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /No clear answer.*can't be placed twice/,
    );
    await user.keyboard("{Enter}");
    await waitFor(() => expect(place).toHaveBeenCalledTimes(2));
    await screen.findByRole("alert");
    await user.keyboard("{Escape}");
    await user.click(button("Review order"));
    await user.keyboard("{Enter}");
    await screen.findByText("Filled: Buy 1 RELIANCE");

    await user.click(button("Review order"));
    await user.keyboard("{Enter}");
    await waitFor(() => expect(place).toHaveBeenCalledTimes(4));
    const ids = place.mock.calls.map(([ticket]) => ticket.client_order_id);
    expect(new Set(ids.slice(0, 3)).size).toBe(1);
    expect(ids[3]).not.toBe(ids[0]);
  });

  it("keeps the id when the login ran out before an unanswered order could be sent again", async () => {
    let calls = 0;
    const { user, place } = await setup({}, async (ticket) => {
      calls += 1;
      if (calls === 1) throw new ApiError("network", "The backend can't be reached.");
      if (calls === 2) throw new ApiError("unauthorized", "Sign in again.", 401);
      return filled(ticket);
    });
    await user.click(button("Review order"));
    await user.keyboard("{Enter}");
    await screen.findByRole("alert");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(place).toHaveBeenCalledTimes(2));
    // The first try may have saved the order, so this refusal can't say "Not placed".
    expect(await screen.findByRole("alert")).toHaveTextContent(/No clear answer.*Sign in again/);
    await user.keyboard("{Enter}");
    await screen.findByText("Filled: Buy 1 RELIANCE");
    const ids = place.mock.calls.map(([ticket]) => ticket.client_order_id);
    expect(new Set(ids).size).toBe(1);
  });

  it("uses the same id again after the panel was closed without an answer", async () => {
    let calls = 0;
    const answer = async (ticket: OrderTicket) => {
      calls += 1;
      if (calls === 1) throw new ApiError("network", "The backend can't be reached.");
      return filled(ticket);
    };
    const first = await setup({}, answer);
    await first.user.click(button("Review order"));
    await first.user.keyboard("{Enter}");
    await screen.findByRole("alert");
    first.unmount();

    const second = await setup({}, answer);
    await second.user.click(button("Review order"));
    await second.user.keyboard("{Enter}");
    await screen.findByText("Filled: Buy 1 RELIANCE");
    expect(second.place.mock.calls[0]?.[0].client_order_id).toBe(
      first.place.mock.calls[0]?.[0].client_order_id,
    );
  });

  it("uses the same id again after the page was reloaded without an answer", async () => {
    // What an earlier load of this page left behind.
    sessionStorage.setItem(
      "harness.unanswered-orders",
      JSON.stringify([
        {
          symbol: "RELIANCE",
          side: "BUY",
          quantity: 1,
          order_type: "MARKET",
          price: null,
          trigger_price: null,
          client_order_id: "from-before-the-reload",
        },
      ]),
    );
    const { user, place } = await setup();
    await user.click(button("Review order"));
    await user.click(button("Buy 1 RELIANCE"));
    expect(await screen.findByText("Filled: Buy 1 RELIANCE")).toBeVisible();
    expect(place).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ client_order_id: "from-before-the-reload" }),
    );
    expect(sessionStorage.getItem("harness.unanswered-orders")).toBe("[]");
  });

  it("works on a page opened over plain http, which has no crypto.randomUUID", async () => {
    vi.stubGlobal("crypto", { getRandomValues: crypto.getRandomValues.bind(crypto) });
    try {
      const { user } = await setup();
      await user.click(button("Review order"));
      expect(button("Buy 1 RELIANCE")).toHaveFocus();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("says at once that no answer came, also while the account can't be read", async () => {
    let down = false;
    const { user } = renderPanel(<OrderTicketPanel />, {
      getAccount: () => (down ? new Promise(() => {}) : Promise.resolve(makeAccount())),
      placeOrder: async () => {
        down = true;
        throw new ApiError("unreachable", "The backend isn't answering.");
      },
    });
    await user.click(await screen.findByRole("button", { name: "Review order" }));
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(/No clear answer/);
    expect(button("Back")).toHaveAttribute("aria-disabled", "false");
  });

  it.each(["unavailable", "core_unavailable", "not_writer"])(
    "says an order was not placed when the backend says so with %s",
    async (code) => {
      const { user } = await setup({}, async () => {
        throw new ApiError(code, "Nothing was changed.", 503);
      });
      await user.click(button("Review order"));
      await user.keyboard("{Enter}");
      const note = await screen.findByRole("alert");
      expect(note).toHaveTextContent("Not placed: Buy 1 RELIANCE");
      expect(note).not.toHaveTextContent(/may have gone through/);
    },
  );

  it("does not say so of an outcome the backend can't tell", async () => {
    const { user } = await setup({}, async () => {
      throw new ApiError("outcome_unknown", "We can't tell whether that was saved.", 503);
    });
    await user.click(button("Review order"));
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(/No clear answer/);
  });

  it("gives a changed order a new id", async () => {
    const { user, place } = await setup({}, async () => {
      throw new ApiError("network", "The backend can't be reached.");
    });
    await user.click(button("Review order"));
    await user.keyboard("{Enter}");
    await screen.findByRole("alert");
    await user.keyboard("{Escape}");
    await user.click(button("Raise quantity"));
    await user.click(button("Review order"));
    await user.keyboard("{Enter}");
    await waitFor(() => expect(place).toHaveBeenCalledTimes(2));
    const [first, second] = place.mock.calls.map(([ticket]) => ticket.client_order_id);
    expect(second).not.toBe(first);
  });

  it("does not call an order waiting while its outcome is not proven", async () => {
    const { user } = await setup({}, async (ticket) => ({
      ...filled(ticket),
      status: "OPEN",
      state: "UNKNOWN",
    }));
    await user.click(button("Review order"));
    await user.keyboard("{Enter}");
    const note = await screen.findByRole("alert");
    expect(note).toHaveTextContent("Not confirmed: Buy 1 RELIANCE");
    expect(note).toHaveTextContent(/Do not send it again/);
  });

  it("shows why the backend rejected an order", async () => {
    const { user } = await setup({}, async (ticket) => ({
      ...filled(ticket),
      status: "REJECTED",
      reason: "You already hold 10 positions.",
    }));
    await user.click(button("Review order"));
    await user.keyboard("{Enter}");
    const note = await screen.findByRole("alert");
    expect(note).toHaveTextContent("Rejected: Buy 1 RELIANCE");
    expect(note).toHaveTextContent("You already hold 10 positions.");
    expect(button("Review order")).toBeEnabled();
  });
});

describe("filling in", () => {
  it("says when the price is an old close and not the current one", async () => {
    const { tick } = await setup();
    expect(screen.queryByText(/^Close of/)).toBeNull();
    tick(makeQuote("RELIANCE", 100, { time: Date.UTC(2026, 11, 18, 10), is_close: true }));
    expect(screen.getByText(/^Close of 18 Dec/)).toBeVisible();
  });

  it("shows prices only when the type needs them, and later ticks don't change them", async () => {
    const { user, tick } = await setup();
    expect(screen.queryByRole("textbox", { name: /price/ })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "SL" }));
    expect(field("Trigger price")).toHaveValue("100.00");
    expect(field("Limit price")).toHaveValue("100.00");
    tick(makeQuote("RELIANCE", 120, { time: 2 }));
    expect(field("Limit price")).toHaveValue("100.00");
    await user.click(screen.getByRole("radio", { name: "SL-M" }));
    expect(screen.queryByRole("textbox", { name: "Limit price" })).toBeNull();
    await user.click(button("Raise trigger price"));
    expect(field("Trigger price")).toHaveValue("100.01");
  });

  it("puts each message next to its field and moves there", async () => {
    const { user, place } = await setup();
    await user.click(screen.getByRole("radio", { name: "LIMIT" }));
    await user.clear(field("Limit price"));
    await user.click(button("Review order"));
    expect(field("Limit price")).toHaveAccessibleDescription("Enter a limit price.");
    await waitFor(() => expect(field("Limit price")).toHaveFocus());
    await user.type(field("Limit price"), "99.95");
    expect(field("Limit price")).toBeValid();
    expect(place).not.toHaveBeenCalled();
  });

  it("follows the live price in the value lines", async () => {
    const { user, tick } = await setup();
    await user.clear(field("Quantity"));
    await user.type(field("Quantity"), "10");
    expect(screen.getByText("₹1,000.00")).toBeVisible();
    expect(screen.getByText("₹9,99,000.00")).toBeVisible();
    tick(makeQuote("RELIANCE", 110, { time: 2 }));
    expect(screen.getByText("₹1,100.00")).toBeVisible();
  });

  it("takes a waiting market order off the free cash, at the live price", async () => {
    const waiting = makeOrder({ symbol: "TCS", order_type: "MARKET", price: null });
    const { tick } = await setup({ orders: [waiting] });
    tick(makeQuote("TCS", 200));
    expect(screen.getByText(/₹2,000\.00 is held for waiting orders/)).toBeVisible();
    expect(screen.getByText("₹9,97,900.00")).toBeVisible();
  });

  it("picks a share of what can be bought or sold", async () => {
    const { user } = await setup({ positions: [makePosition({ sellable_quantity: 8 })] });
    await user.click(button("50% of what you can buy"));
    expect(field("Quantity")).toHaveValue("995");
    await user.click(screen.getByRole("radio", { name: "Sell" }));
    await user.click(button("25% of what you can sell"));
    expect(field("Quantity")).toHaveValue("2");
  });

  it("explains a pick that comes to nothing", async () => {
    const { user } = await setup();
    await user.click(screen.getByRole("radio", { name: "Sell" }));
    await user.click(button("100% of what you can sell"));
    expect(field("Quantity")).toHaveAccessibleDescription(/You hold no RELIANCE/);
  });

  it("takes an order from another panel and moves to the quantity", async () => {
    const { user } = await setup({ positions: [makePosition({ symbol: "TCS" })] });
    act(() =>
      useIntents.getState().openTicket({ symbol: "TCS", side: "SELL", quantity: 7, price: 99.98 }),
    );
    expect(screen.getByRole("heading", { name: "TCS NSE" })).toBeVisible();
    expect(screen.getByRole("radio", { name: "Sell" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "LIMIT" })).toBeChecked();
    expect(field("Quantity")).toHaveValue("7");
    expect(field("Quantity")).toHaveFocus();
    expect(field("Limit price")).toHaveValue("99.98");

    await user.click(button("Review order"));
    const review = screen.getByRole("region", { name: "Review paper order" });
    expect(within(review).getByRole("button", { name: "Sell 7 TCS" })).toBeVisible();
  });

  it("starts again for another symbol, so an old price can't be used", async () => {
    const { user } = await setup();
    await user.click(screen.getByRole("radio", { name: "LIMIT" }));
    act(() => usePreferences.getState().setSymbol("INFY"));
    expect(screen.queryByRole("textbox", { name: "Limit price" })).toBeNull();
    expect(screen.getByRole("heading", { name: "INFY NSE" })).toBeVisible();
  });
});

it("refuses an order for an index with the reason, also when another panel asks", async () => {
  usePreferences.setState({ symbol: "INDEX:SAMPLE" });
  renderPanel(<OrderTicketPanel />, { getAccount: async () => makeAccount() });
  act(() => useIntents.getState().openTicket({ symbol: "INDEX:SAMPLE", side: "BUY" }));
  expect(await screen.findByText("An index can't be bought or sold")).toBeVisible();
  expect(screen.queryByRole("form")).toBeNull();
});

describe("stopped trading", () => {
  it("disables the form and gives the reason", async () => {
    await setup({
      trading_state: "HALTED",
      trading_state_reason: "Daily loss limit reached.",
    });
    expect(screen.getByText(/Daily loss limit reached\./)).toBeVisible();
    expect(field("Quantity")).toBeDisabled();
    expect(button("Review order")).toBeDisabled();
  });
});

it("says that only sells go through while reducing, and leaves the form open for them", async () => {
  await setup({ trading_state: "REDUCING", trading_state_reason: "Fell 10% from the peak." });
  expect(screen.getByText("Only sells go through")).toBeVisible();
  expect(screen.getByText(/Fell 10% from the peak\./)).toBeVisible();
  expect(button("Review order")).toBeEnabled();
});

function WithRefresh() {
  const { refetch } = useAccount();
  return (
    <>
      <OrderTicketPanel />
      <button onClick={() => void refetch()}>Look again</button>
    </>
  );
}

describe("only sells", () => {
  const only = {
    trading_state: "REDUCING",
    trading_state_reason: "Careful.",
    positions: [makePosition()],
  } as const;

  it("turns Buy off and places a sell", async () => {
    const { user, place } = await setup({ ...only, positions: [...only.positions] });
    expect(screen.getByRole("radio", { name: "Buy" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: "Sell" })).toBeChecked();
    await user.click(button("Review order"));
    expect(place).not.toHaveBeenCalled();
    await user.click(button("Sell 1 RELIANCE"));
    await waitFor(() => expect(place).toHaveBeenCalledOnce());
    expect(place.mock.calls[0]?.[0].side).toBe("SELL");
  });

  it("never swaps the side of a buy that someone asked for", async () => {
    const { user, place } = await setup({ ...only, positions: [...only.positions] });
    act(() => useIntents.getState().openTicket({ symbol: "RELIANCE", side: "BUY" }));
    expect(screen.getByRole("radio", { name: "Buy" })).toBeChecked();
    expect(button("Review order")).toBeDisabled();
    expect(button("Review order")).toHaveAccessibleDescription(/Only sells are allowed now/);
    await user.type(field("Quantity"), "{Enter}");
    expect(screen.queryByRole("region", { name: "Review paper order" })).toBeNull();
    expect(place).not.toHaveBeenCalled();
  });

  it("holds back a buy that was under review when the state changed", async () => {
    let state: AccountSnapshot = makeAccount();
    const place = vi.fn(answerFilled);
    const { user, tick } = renderPanel(<WithRefresh />, {
      getAccount: async () => state,
      placeOrder: place,
    });
    tick(makeQuote("RELIANCE", 100));
    await user.click(await screen.findByRole("button", { name: "Review order" }));
    state = makeAccount({ trading_state: "REDUCING" });
    await user.click(screen.getByText("Look again"));
    await waitFor(() => expect(button("Buy 1 RELIANCE")).toHaveAttribute("aria-disabled", "true"));
    await user.click(button("Buy 1 RELIANCE"));
    expect(place).not.toHaveBeenCalled();
  });
});

it("shows what the order does to the limits before the last press", async () => {
  const { user, place } = await setup({ positions: [makePosition({ symbol: "TCS" })] });
  await user.clear(field("Quantity"));
  await user.type(field("Quantity"), "2000");
  await user.click(screen.getByRole("radio", { name: "LIMIT" }));
  await user.click(button("Review order"));
  const review = within(screen.getByRole("region", { name: "Review paper order" }));
  expect(review.getByRole("row", { name: /^RELIANCE, of equity/ })).toHaveTextContent(
    "0.00%19.98%25%",
  );
  expect(review.getByRole("row", { name: /^Stocks held/ })).toHaveTextContent("1210");
  expect(review.getByText(/Every limit is checked again/)).toBeVisible();
  expect(button("Buy 2,000 RELIANCE")).toHaveTextContent("Buy 2,000 RELIANCE, paper");
  expect(button("Buy 2,000 RELIANCE")).toHaveAccessibleDescription(/No real money/);
  expect(place).not.toHaveBeenCalled();
});

it("offers to try again when the account did not load", async () => {
  renderPanel(<OrderTicketPanel />);
  expect(await screen.findByRole("button", { name: "Try again" })).toBeVisible();
});

it("says an order waits for a close when the backend fills it", async () => {
  renderPanel(<OrderTicketPanel />, { kind: "api", getAccount: async () => makeAccount() });
  expect(
    await screen.findByText("Waits for the next session's close, then fills there."),
  ).toBeVisible();
});
