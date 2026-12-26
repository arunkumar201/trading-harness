import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import { useAccount } from "@/api/queries";
import type { ChatEvent, OrderDraft, OrderView, ToolResult } from "@/api/types";
import { makeAccount, renderPanel } from "@/test/render";
import { makeDollarAccount, US } from "@/test/two-markets";
import { useIntents } from "@/workspace/preferences";

import { ChatPanel, resetChat } from ".";
import { useDrafts } from "./drafts";
import { useChatStore } from "./store";

const Account = () => <span>{useAccount().data?.cash}</span>;

const MINUTE = 60_000;
const inMs = (ms: number) => new Date(Date.now() + ms).toISOString();

const draftOf = (changes: Partial<OrderDraft> = {}): OrderDraft => ({
  id: "d1",
  ticket: {
    symbol: "TCS",
    side: "BUY",
    quantity: 10,
    order_type: "LIMIT",
    price: "3500",
    trigger_price: null,
  },
  currency: "INR",
  estimated_value: "35000",
  estimated_charges: "41.65",
  draft_hash: "h1",
  expires_at: inMs(5 * MINUTE),
  ...changes,
});

const orderOf = (changes: Partial<OrderView> = {}): OrderView => ({
  id: "S-4",
  symbol: "TCS",
  currency: "INR",
  side: "BUY",
  quantity: 10,
  filled_quantity: 10,
  order_type: "LIMIT",
  price: "3500",
  trigger_price: null,
  status: "COMPLETE",
  average_price: "3490",
  charges: "41.5",
  reason: null,
  placed_at: "2026-12-22T05:30:00Z",
  filled_at: null,
  ...changes,
});

const resultOf = (draft: unknown): ToolResult => ({
  summary: "Draft of Buy 10 TCS.",
  data: { draft },
  source: "Paper account",
  as_of: null,
  synthetic: false,
});

type Confirm = HarnessApi["confirmDraft"];
const confirms = (order = orderOf()) => vi.fn<Confirm>(async () => order);

/** The chat after someone asked for an order. */
async function ask(
  methods: Partial<HarnessApi>,
  /** A function is called when the answer arrives. */
  draft: unknown = draftOf(),
  panel = <ChatPanel />,
) {
  const events = (): ChatEvent[] => [
    { type: "conversation", id: "c1" },
    { type: "tool_start", call_id: "1", name: "draft_paper_order", arguments: {} },
    {
      type: "tool_end",
      call_id: "1",
      name: "draft_paper_order",
      ok: true,
      result: resultOf(typeof draft === "function" ? draft() : draft),
    },
    { type: "done", message_id: "m1" },
  ];
  const view = renderPanel(panel, {
    streamChat: async function* () {
      yield* events();
    },
    ...methods,
  });
  await view.user.type(box(), "/buy TCS 10 limit 3500{Enter}");
  await screen.findByRole("button", { name: /^Checked the order (Drafted|Done)/ });
  return view;
}

/** A backend that answers when the test says so. */
function slowConfirm() {
  const answers: ((order: OrderView) => void)[] = [];
  const confirmDraft = vi.fn<Confirm>(() => new Promise((resolve) => answers.push(resolve)));
  return { confirmDraft, answer: () => act(async () => answers.shift()?.(orderOf())) };
}

const box = () => screen.getByRole("textbox", { name: "Message" });
const card = () => screen.getByRole("group", { name: "Paper order: Buy 10 TCS" });
const status = () => within(card()).getByRole("status");
const button = (name: RegExp) => within(card()).getByRole("button", { name });
const left = () => Number(/Time left0 min (\d+) s/.exec(card().textContent ?? "")?.[1]);
const noButton = (name: RegExp) =>
  expect(within(card()).queryByRole("button", { name })).not.toBeInTheDocument();

beforeEach(() => {
  resetChat();
  sessionStorage.clear();
  useDrafts.setState({ drafts: {} });
  useChatStore.setState({ draft: "", handledDraftId: 0 });
  useIntents.setState({ chatDraft: null });
});

it("shows the order in plain words and places nothing by itself", async () => {
  const confirmDraft = confirms();
  await ask({ confirmDraft });
  const text = card();
  expect(text).toHaveTextContent("Paper money");
  expect(text).toHaveTextContent("AccountPaper account");
  expect(text).toHaveTextContent("SideBuy");
  expect(text).toHaveTextContent("StockTCS, NSE");
  expect(text).toHaveTextContent("Quantity10 shares");
  expect(text).toHaveTextContent("Order typeLimit");
  expect(text).toHaveTextContent("Price₹3,500.00 or better");
  expect(text).toHaveTextContent("Value, about₹35,000.00");
  expect(text).toHaveTextContent("Charges, about₹41.65");
  expect(text).toHaveTextContent("Price dataFrom the market");
  expect(text).toHaveTextContent(/Time left(4 min 5\d|5 min 0) s/);
  expect(status()).toHaveTextContent(/only if you confirm.*Open until \d\d:\d\d:\d\d IST/);
  expect(button(/^Confirm/)).toHaveAccessibleName("Confirm Buy 10 TCS, paper");
  expect(button(/^Dismiss/)).toHaveAccessibleName("Dismiss Buy 10 TCS");
  expect(button(/^Confirm/)).not.toHaveFocus();
  expect(screen.getByText(/An order draft waits for you to confirm/)).toBeInTheDocument();
  expect(confirmDraft).not.toHaveBeenCalled();
});

it("names the exchange and the trigger price", async () => {
  const { ticket } = draftOf();
  const stop = {
    ...ticket,
    symbol: "BSE:TCS",
    order_type: "SL-M",
    price: null,
    trigger_price: "3600",
  };
  await ask({}, draftOf({ ticket: stop as OrderDraft["ticket"] }));
  const text = screen.getByRole("group", { name: /BSE/ });
  expect(text).toHaveTextContent("StockTCS, BSE");
  expect(text).toHaveTextContent("Trigger price₹3,600.00");
  expect(text).toHaveTextContent("PriceThe market price");
});

it("says what the order would do to the account while it can still be confirmed", async () => {
  const { user } = await ask({ getAccount: async () => makeAccount() });
  await waitFor(() => expect(card()).toHaveTextContent("Cash after, about₹9,64,958.35"));
  expect(card()).toHaveTextContent("Order size limit17.50% of ₹2,00,000");
  expect(card()).toHaveTextContent("Of the account after3.50%, limit 25%");
  await user.click(button(/^Dismiss/));
  expect(card()).not.toHaveTextContent("Cash after");
});

it("places the order on Confirm, says what became of it and refreshes the account", async () => {
  const getAccount = vi.fn(async () => makeAccount());
  const confirmDraft = confirms();
  const panels = (
    <>
      <ChatPanel />
      <Account />
    </>
  );
  const { user } = await ask({ confirmDraft, getAccount }, draftOf(), panels);
  // The card reads the account too, for what the order would leave.
  const reads = getAccount.mock.calls.length;
  await user.click(button(/^Confirm/));
  expect(confirmDraft).toHaveBeenCalledExactlyOnceWith("d1", "h1");
  expect(status()).toHaveTextContent("Filled at ₹3,490.00. Charges ₹41.50. Order S-4.");
  expect(getAccount).toHaveBeenCalledTimes(reads + 1);
  noButton(/^Confirm/);
  noButton(/^Dismiss/);
  expect(card()).toHaveFocus();
});

it("places it once however often and however Confirm is pressed", async () => {
  const { confirmDraft, answer } = slowConfirm();
  const { user, unmount } = await ask({ confirmDraft });
  await user.dblClick(button(/^Confirm/));
  await user.keyboard("{Enter}");
  expect(button(/^Sending/)).toHaveAttribute("aria-disabled", "true");
  expect(button(/^Sending/)).toHaveFocus();
  await user.click(button(/^Dismiss/));
  // Closing the panel and coming back is no way round it either.
  unmount();
  const again = renderPanel(<ChatPanel />, { confirmDraft });
  await again.user.click(button(/^Sending/));
  await answer();
  expect(status()).toHaveTextContent(/^Filled/);
  expect(confirmDraft).toHaveBeenCalledOnce();
});

it("works from the keyboard", async () => {
  const confirmDraft = confirms();
  const { user } = await ask({ confirmDraft });
  act(() => screen.getByRole("log").focus());
  await user.tab();
  expect(screen.getByRole("button", { name: /^Checked the order/ })).toHaveFocus();
  await user.tab();
  expect(button(/^Confirm/)).toHaveFocus();
  await user.tab();
  expect(button(/^Dismiss/)).toHaveFocus();
  await user.keyboard(" ");
  expect(card()).toHaveFocus();
  expect(confirmDraft).not.toHaveBeenCalled();
});

it("hides the card on Dismiss, throws the draft away and places nothing", async () => {
  const confirmDraft = confirms();
  const dismissDraft = vi.fn(async (_id: string) => {});
  const { user } = await ask({ confirmDraft, dismissDraft });
  await user.click(button(/^Dismiss/));
  expect(card()).toHaveTextContent(/^You dismissed this draft\. Nothing was sent\.$/);
  expect(card()).toHaveFocus();
  expect(confirmDraft).not.toHaveBeenCalled();
  expect(dismissDraft).toHaveBeenCalledExactlyOnceWith(expect.any(String));
});

it("does not say nothing was sent when the draft was already confirmed elsewhere", async () => {
  const dismissDraft = vi.fn(async (_id: string) => {
    throw new ApiError("conflict", "This draft was already confirmed.", 409);
  });
  const { user } = await ask({ dismissDraft });
  await user.click(within(card()).getByRole("button", { name: /Dismiss/ }));
  await waitFor(() => expect(card()).toHaveTextContent(/may have gone through.*under Orders/));
  expect(card()).not.toHaveTextContent("Nothing was sent");
});

it("shows why the kill switch or a rule refused it, and offers to ask again", async () => {
  const reason = "The kill switch is on.";
  const { user } = await ask({ confirmDraft: confirms(orderOf({ status: "REJECTED", reason })) });
  await user.click(button(/^Confirm/));
  expect(status()).toHaveTextContent(`Rejected. ${reason}`);
  noButton(/^Confirm/);
  await user.click(button(/^Ask again/));
  expect(box()).toHaveValue("/buy TCS 10 limit 3500");
  expect(box()).toHaveFocus();
});

it("keeps the card after a failure and lets the person confirm again", async () => {
  const confirmDraft = confirms()
    .mockRejectedValueOnce(new ApiError("rate_limited", "Too many requests.", 429))
    .mockRejectedValueOnce(new ApiError("timeout", "The backend took too long."));
  const { user } = await ask({ confirmDraft });
  await user.click(button(/^Confirm/));
  expect(status()).toHaveTextContent("Not placed. Too many requests.");
  expect(button(/^Confirm/)).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(status()).toHaveTextContent(/No clear answer.*took too long.*placed only once/);
  await user.keyboard("{Enter}");
  expect(status()).toHaveTextContent(/^Filled/);
  expect(confirmDraft).toHaveBeenCalledTimes(3);
});

it.each([
  [410, /expired.*If you confirmed it before, its order is under Orders/],
  [404, /not open any more.*may have gone through/],
])("closes the card when the backend answers %i", async (code, words) => {
  const confirmDraft = confirms().mockRejectedValue(new ApiError("x", "No.", code));
  const { user } = await ask({ confirmDraft });
  await user.click(button(/^Confirm/));
  expect(status()).toHaveTextContent(words);
  noButton(/^Confirm/);
  expect(button(/^Ask again/)).toBeVisible();
  expect(card()).toHaveFocus();
});

it("says so when the draft changed after it was shown, and can't be confirmed again", async () => {
  const changed = new ApiError("draft_changed", "Changed.", 409);
  const { user } = await ask({ confirmDraft: confirms().mockRejectedValue(changed) });
  await user.click(button(/^Confirm/));
  expect(status()).toHaveTextContent(/changed after it was shown.*placed nothing\.$/);
  noButton(/^Confirm/);
  // A new look: the order as it was shown is asked for again, and gets a card of its own.
  await user.click(button(/^Ask again/));
  expect(box()).toHaveValue("/buy TCS 10 limit 3500");
});

it("says that nothing was placed when the backend knows that much", async () => {
  const stopped = new ApiError("core_unavailable", "Trading can't be reached.", 503);
  const { user } = await ask({ confirmDraft: confirms().mockRejectedValue(stopped) });
  await user.click(button(/^Confirm/));
  expect(status()).toHaveTextContent("Not placed. Trading can't be reached.");
  expect(button(/^Confirm/)).toBeVisible();
});

it("counts the time left down, outside the text that a screen reader is told of", async () => {
  await ask({}, () => draftOf({ expires_at: inMs(30_000) }));
  const first = left();
  await waitFor(() => expect(left()).toBeLessThan(first), { timeout: 3000 });
  expect(status()).not.toHaveTextContent("Time left");
});

it("expires on its own, without losing the keyboard", async () => {
  await ask({}, () => draftOf({ expires_at: inMs(1000) }));
  act(() => button(/^Confirm/).focus());
  await waitFor(() => noButton(/^Confirm/), { timeout: 3000 });
  expect(status()).toHaveTextContent(/has expired/);
  expect(card()).toHaveFocus();
});

it("does not say that nothing was placed when a press got no answer before it expired", async () => {
  const confirmDraft = confirms().mockRejectedValue(new ApiError("unreachable", "No answer."));
  const { user } = await ask({ confirmDraft }, () => draftOf({ expires_at: inMs(1000) }));
  await user.click(button(/^Confirm/));
  await waitFor(() => expect(status()).toHaveTextContent(/expired.*may have gone through/), {
    timeout: 3000,
  });
});

it("offers nothing to confirm when the draft can't be read", async () => {
  await ask({}, { ...draftOf(), expires_at: "soon" });
  expect(screen.getByText(/nothing to confirm. Use the Trade panel/)).toBeVisible();
  expect(screen.queryByRole("button", { name: /^Confirm/ })).toBeNull();
});

/** The same chat, opened from the history. */
async function openLater(draft: OrderDraft) {
  const time = "2026-12-22T05:00:00Z";
  const call = { call_id: "1", name: "draft_paper_order", arguments: {}, ok: true, error: null };
  const message = { id: "m1", role: "assistant", content: "", created_at: time } as const;
  const { user } = renderPanel(<ChatPanel />, {
    listConversations: async () => [{ id: "c1", title: "Buy", created_at: time, updated_at: time }],
    getConversation: async () => ({
      id: "c1",
      title: "Buy",
      messages: [{ ...message, tool_calls: [{ ...call, result: resultOf(draft) }] }],
    }),
  });
  await user.click(screen.getByRole("button", { name: "History" }));
  await user.click(await screen.findByRole("menuitem", { name: /Buy/ }));
  await screen.findByRole("button", { name: /^Checked the order (Drafted|Done)/ });
}

it("shows an old draft as expired when its chat is opened later", async () => {
  await openLater(draftOf({ expires_at: inMs(-MINUTE) }));
  expect(status()).toHaveTextContent(/expired.*If you confirmed it before/);
  noButton(/^Confirm/);
});

it("remembers a confirmed draft after a reload, and a press that the reload cut off", async () => {
  const { user, unmount } = await ask({ confirmDraft: confirms() });
  await user.click(button(/^Confirm/));
  unmount();
  resetChat();
  await act(async () => useDrafts.persist.rehydrate());
  await openLater(draftOf());
  expect(status()).toHaveTextContent(/^Filled/);

  act(() => useDrafts.setState({ drafts: { d1: { kind: "sending", unclear: false } } }));
  await act(async () => useDrafts.persist.rehydrate());
  expect(status()).toHaveTextContent(/No clear answer/);
  expect(button(/^Confirm/)).toBeVisible();
});

it("drafts and then trades on the sample account", async () => {
  const api = createSampleApi({ storage: null, latencyMs: 0, tickMs: MINUTE });
  const before = (await api.getAccount()).orders.length;
  const { user } = renderPanel(<ChatPanel />, api);
  await user.type(box(), "/buy TCS 10{Enter}");
  await screen.findByRole("group", { name: "Paper order: Buy 10 TCS" });
  expect(card()).toHaveTextContent("Price dataSample data, not a real market");
  expect((await api.getAccount()).orders).toHaveLength(before);
  await user.click(button(/^Confirm/));
  await waitFor(() => expect(status()).toHaveTextContent(/^Filled/));
  expect((await api.getAccount()).orders).toHaveLength(before + 1);
});

it("writes an order for a US share in dollars, with rupees beside its value", async () => {
  const ticket = { ...draftOf().ticket, symbol: US, price: "49.50" };
  const draft = draftOf({
    ticket,
    currency: "USD",
    estimated_value: "495.00",
    estimated_charges: "0.35",
  });
  await ask({ kind: "api", getAccount: async () => makeDollarAccount() }, draft);
  const found = screen.getByRole("group", { name: "Paper order: Buy 10 HARBYLUX NYSE" });
  const line = (name: string) => within(found).getByText(name).nextSibling;
  await waitFor(() => expect(line("Value, about")).toHaveTextContent("$495.00 ≈ ₹42,075"));
  expect(line("Price")).toHaveTextContent("$49.50 or better");
  expect(line("Charges, about")).toHaveTextContent("$0.35");
  expect(line("Cash after, about")).toHaveTextContent("$9,004.65");
  // ₹42,075 of the limit of ₹2,00,000, and $995 of an account worth ₹18,50,000.
  expect(line("Order size limit")).toHaveTextContent("21.04% of ₹2,00,000");
  expect(line("Of the account after")).toHaveTextContent("4.57%, limit 25%");
  expect(line("Fills")).toHaveTextContent("At the next session's close or later");
});
