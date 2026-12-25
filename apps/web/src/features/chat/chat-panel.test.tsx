import { act, createEvent, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { useAccount } from "@/api/queries";
import type { ChatEvent, Conversation, ServicesData, ToolResult } from "@/api/types";
import { makeAccount, renderPanel } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { ChatPanel, resetChat } from ".";
import { EMPTY_CHAT, rememberChat, rememberedChat, useChatStore } from "./store";
import { changesAccount, toolTitle } from "./tool-info";

const Account = () => <span>{useAccount().data?.cash}</span>;

/** A stream the test feeds by hand. It stops with an AbortError, as the real one does. */
function manualChat() {
  const queue: (ChatEvent | Error)[] = [];
  let wake: (() => void) | undefined;
  const requests: { conversation_id: string | null; message: string }[] = [];
  const streamChat: HarnessApi["streamChat"] = async function* (request, options) {
    requests.push(request);
    options?.signal?.addEventListener("abort", () => {
      queue.push(new DOMException("Stopped", "AbortError"));
      wake?.();
    });
    for (;;) {
      const next = queue.shift();
      if (next instanceof Error) throw next;
      if (next) {
        yield next;
        if (next.type === "done" || next.type === "error") return;
      } else {
        await new Promise<void>((resolve) => (wake = resolve));
      }
    }
  };
  const emit = (...events: (ChatEvent | Error)[]) =>
    act(async () => {
      queue.push(...events);
      wake?.();
      await new Promise((resolve) => setTimeout(resolve, 40));
    });
  return { streamChat, emit, requests };
}

const services = (mode: "gemini" | "commands"): ServicesData => ({
  services: [],
  chat: { mode, model: null },
  live_trading: false,
});

const result = (extra: Partial<ToolResult> = {}): ToolResult => ({
  summary: "RELIANCE is at 2,900.00",
  data: { symbol: "RELIANCE" },
  source: "Simulated market",
  as_of: "2026-12-22",
  synthetic: true,
  ...extra,
});

const box = () => screen.getByRole("textbox", { name: "Message" });
const log = () => within(screen.getByRole("log"));

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  resetChat();
  useChatStore.setState({ draft: "", handledDraftId: 0 });
  useIntents.setState({ chatDraft: null, backtestId: null });
  usePreferences.setState({ symbol: "TCS", dockTab: "positions" });
});

it("sends a question, streams the answer and announces it once at the end", async () => {
  const chat = manualChat();
  const { user } = renderPanel(
    <StrictMode>
      <ChatPanel />
    </StrictMode>,
    { streamChat: chat.streamChat },
  );
  await user.type(box(), "How is TCS?{Enter}");
  expect(chat.requests).toEqual([{ conversation_id: null, message: "How is TCS?" }]);
  expect(box()).toHaveValue("");
  await chat.emit(
    { type: "conversation", id: "c1" },
    { type: "token", text: "It is " },
    { type: "token", text: "**up**." },
  );
  expect(log().getByText("up")).toBeVisible();
  expect(screen.getByRole("status")).toBeEmptyDOMElement();
  await chat.emit({ type: "done", message_id: "m1" });
  expect(screen.getByRole("status")).toHaveTextContent("Answer: It is up.");
  await user.type(box(), "And now?{Enter}");
  expect(chat.requests[1]).toEqual({ conversation_id: "c1", message: "And now?" });
});

it("writes a new line on Shift+Enter and sends nothing while a word is being composed", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "one{Shift>}{Enter}{/Shift}two");
  expect(box()).toHaveValue("one\ntwo");
  const enter = createEvent.keyDown(box(), { key: "Enter", isComposing: true });
  fireEvent(box(), enter);
  expect(chat.requests).toHaveLength(0);
});

it("stops an answer and keeps what arrived", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "Long story{Enter}");
  await chat.emit({ type: "token", text: "Once upon" });
  // One answer at a time: the next question waits in the box.
  await user.type(box(), "next{Enter}");
  expect(chat.requests).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Stop" }));
  expect(log().getByText("Once upon")).toBeVisible();
  expect(screen.getByText("You stopped this answer.")).toBeVisible();
  expect(box()).toHaveValue("next");
  await chat.emit();
  expect(screen.queryByText("Try again")).toBeNull();
});

it("keeps the answer coming while the panel is closed", async () => {
  const chat = manualChat();
  const first = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await first.user.type(box(), "Hi{Enter}");
  first.unmount();
  await chat.emit({ type: "token", text: "Hello there" }, { type: "done", message_id: null });
  renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  expect(log().getByText("Hello there")).toBeVisible();
});

it("shows an error, keeps the question and tries again", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "Hi{Enter}");
  await chat.emit(new ApiError("offline", "The backend did not answer."));
  expect(log().getByText("The backend did not answer.")).toBeVisible();
  expect(log().getByText("Hi")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(chat.requests.map((request) => request.message)).toEqual(["Hi", "Hi"]);
  expect(log().getAllByText("Hi")).toHaveLength(1);
  expect(log().queryByText("The backend did not answer.")).toBeNull();
});

it("warns before a retry that could place an order twice", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "Buy ten{Enter}");
  await chat.emit(
    { type: "tool_start", call_id: "1", name: "paper.place_order", arguments: {} },
    { type: "tool_end", call_id: "1", name: "paper.place_order", ok: true, result: result() },
    { type: "error", message: "The model failed." },
  );
  expect(screen.getByText(/Check your orders before you try again/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Try again anyway" })).toBeVisible();
});

it("warns before a retry when nobody knows if a tool that places orders finished", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "Buy ten{Enter}");
  const call = { call_id: "1", name: "place_paper_order" };
  await chat.emit(
    { type: "tool_start", ...call, arguments: {} },
    { type: "tool_end", ...call, ok: false, error: "It took longer than 20 seconds." },
    { type: "error", message: "The answer stopped." },
  );
  expect(screen.getByRole("button", { name: "Try again anyway" })).toBeVisible();
});

it("has no order warning after a draft, which places nothing", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "/buy TCS 10{Enter}");
  const call = { call_id: "1", name: "draft_paper_order" };
  await chat.emit(
    { type: "tool_start", ...call, arguments: {} },
    { type: "tool_end", ...call, ok: false, error: "You have too little cash." },
    { type: "error", message: "The answer stopped." },
  );
  expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  expect(screen.queryByText(/An order may have gone through/)).toBeNull();
});

it("keeps the keyboard focus when the pressed button goes away", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "Hi");
  const send = screen.getByRole("button", { name: "Send" });
  await user.click(send);
  expect(box()).toHaveFocus();
  // One element for both would send the draft with the click that stops the answer.
  const stop = screen.getByRole("button", { name: "Stop" });
  expect(stop).not.toBe(send);
  await user.type(box(), "next");
  await user.click(stop);
  expect(box()).toHaveFocus();
  expect(screen.getByRole("button", { name: "Send" })).not.toBe(stop);
  await user.click(screen.getByRole("button", { name: "New chat" }));
  expect(screen.getByRole("log")).toHaveFocus();
  await user.click(screen.getByRole("button", { name: "How is the market today?" }));
  await chat.emit({ type: "error", message: "No." });
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(screen.getByRole("log")).toHaveFocus();
});

it("shows a tool call with its source, raw data and an action", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "price{Enter}");
  const args = { symbol: "RELIANCE" };
  await chat.emit({ type: "tool_start", call_id: "1", name: "get_quote", arguments: args });
  expect(screen.getByText("Running")).toBeVisible();
  const data = { symbol: "RELIANCE", note: "x".repeat(5000) };
  await chat.emit(
    { type: "tool_end", call_id: "1", name: "get_quote", ok: true, result: result({ data }) },
    { type: "done", message_id: null },
  );
  expect(screen.queryByText("Simulated market, 22 Dec 2026")).toBeNull();
  await user.click(screen.getByRole("button", { name: /^Looked up the price of RELIANCE Done/ }));
  expect(screen.getByText("Simulated market, 22 Dec 2026")).toBeVisible();
  expect(screen.getByText("Sample data")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Raw data" }));
  expect(screen.getByLabelText("Raw data")).toHaveTextContent(/cut here, \d+ more characters/);
  await user.click(screen.getByRole("button", { name: "Open chart of RELIANCE" }));
  expect(usePreferences.getState().symbol).toBe("RELIANCE");
});

it("opens a backtest, and says why a tool failed", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "test it{Enter}");
  await chat.emit(
    { type: "tool_start", call_id: "1", name: "run_backtest", arguments: {} },
    {
      type: "tool_end",
      call_id: "1",
      name: "run_backtest",
      ok: true,
      result: result({ data: { id: "bt-7" } }),
    },
    { type: "tool_start", call_id: "2", name: "get_news", arguments: {} },
    {
      type: "tool_end",
      call_id: "2",
      name: "get_news",
      ok: false,
      error: "News is not connected.",
    },
  );
  expect(screen.getByText("Failed")).toBeVisible();
  expect(screen.getByText("News is not connected.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Open backtest" }));
  expect(useIntents.getState().backtestId).toBe("bt-7");
});

it("offers the forecast and the linked headlines of the stock on the chart", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "/fo{Enter}{Enter}");
  expect(chat.requests[0]?.message).toBe("/forecast TCS");
  await chat.emit({ type: "done", message_id: null });
  await user.type(box(), "/im{Enter}{Enter}");
  expect(chat.requests[1]?.message).toBe("/impacts TCS");
});

it("says a tool's summary once when the answer repeats it", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "/quote RELIANCE{Enter}");
  const call = { call_id: "1", name: "get_quote" };
  await chat.emit(
    { type: "tool_start", ...call, arguments: {} },
    { type: "tool_end", ...call, ok: true, result: result() },
  );
  await user.click(screen.getByRole("button", { name: /^Looked up the price/ }));
  expect(log().getByText("RELIANCE is at 2,900.00")).toBeVisible();
  await chat.emit({ type: "token", text: "RELIANCE is at 2,900.00\n\nSource: Test." });
  expect(log().getAllByText("RELIANCE is at 2,900.00")).toHaveLength(1);
  expect(screen.getByText("Simulated market, 22 Dec 2026")).toBeVisible();
});

it("opens the AI view of a stock from its forecast", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "/forecast INFY{Enter}");
  const call = { call_id: "1", name: "get_stock_forecast" };
  await chat.emit(
    { type: "tool_start", ...call, arguments: { symbol: "INFY" } },
    { type: "tool_end", ...call, ok: true, result: result({ data: { symbol: "INFY" } }) },
  );
  await user.click(screen.getByRole("button", { name: "Open AI view of INFY" }));
  expect(usePreferences.getState()).toMatchObject({ symbol: "INFY", rightTab: "predictions" });
  expect(useIntents.getState().panel).toEqual({ id: "predictions" });
});

it("draws a forecast from what the backend sends, with the state of its model", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "/forecast INFY{Enter}");
  const call = { call_id: "1", name: "get_stock_forecast" };
  // The names in harness_api/chat/forecast_tool.py.
  const forecast = {
    horizon: 5,
    target_day: "2026-12-29",
    probability: 0.52,
    net_expected_return: -0.001,
    model: "lgbm-h5-0123",
    model_stage: "shadow",
    track_record: "None of this model's forecasts is finished yet, so it has no track record.",
  };
  await chat.emit(
    { type: "tool_start", ...call, arguments: { symbol: "INFY" } },
    {
      type: "tool_end",
      ...call,
      ok: true,
      result: result({ data: { symbol: "INFY", forecasts: [forecast], without: [] } }),
    },
  );
  const card = screen.getByRole("region", { name: "Forecasts for INFY" });
  expect(card).toHaveTextContent("52% chance of a gain over 5 sessions");
  expect(card).toHaveTextContent("on trial and not proven");
  expect(card).toHaveTextContent("it has no track record");
});

it("opens a research run in its own panel, and not as a backtest", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "/research TCS{Enter}");
  await chat.emit(
    { type: "tool_start", call_id: "1", name: "start_research", arguments: { symbol: "TCS" } },
    {
      type: "tool_end",
      call_id: "1",
      name: "start_research",
      ok: true,
      result: result({ data: { run_id: "r-1", status: "queued", symbol: "TCS" } }),
    },
  );
  expect(screen.getByRole("region", { name: "Research on TCS" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Open backtest" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Open research" }));
  expect(useIntents.getState()).toMatchObject({ researchId: "r-1", panel: { id: "research" } });
});

it("asks for the account again after a paper order", async () => {
  const chat = manualChat();
  const getAccount = vi.fn(async () => makeAccount());
  const { user } = renderPanel(
    <>
      <ChatPanel />
      <Account />
    </>,
    { streamChat: chat.streamChat, getAccount },
  );
  await user.type(box(), "buy{Enter}");
  await waitFor(() => expect(getAccount).toHaveBeenCalledTimes(1));
  await chat.emit(
    { type: "tool_start", call_id: "1", name: "place_order", arguments: {} },
    { type: "tool_end", call_id: "1", name: "place_order", ok: true, result: result() },
  );
  expect(getAccount).toHaveBeenCalledTimes(2);
});

it("works the command menu from the keyboard", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "/");
  expect(screen.getAllByRole("option")).toHaveLength(18);
  await user.type(box(), "p");
  await user.keyboard("{ArrowDown}");
  const active = screen.getByRole("option", { selected: true });
  expect(active).toHaveTextContent("/portfolio");
  expect(box()).toHaveAttribute("aria-activedescendant", active.id);
  await user.keyboard("{ArrowUp}{Tab}");
  expect(box()).toHaveValue("/price TCS");
  expect(chat.requests).toHaveLength(0);
  // The symbol is selected, so typing replaces it.
  await user.keyboard("INFY{Enter}");
  expect(chat.requests[0]?.message).toBe("/price INFY");
});

it("offers the live analysis commands with the stock on the chart", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "/an{Enter}");
  expect(box()).toHaveValue("/analyze TCS");
  await user.clear(box());
  await user.type(box(), "/sc{Enter}{Enter}");
  expect(chat.requests[0]?.message).toBe("/scan");
});

it.each([
  ["replay_backtest", "Backtest replay"],
  ["get_live_analysis", "Live analysis"],
  ["scan_live_analysis", "Live analysis ranking"],
  ["get_analysis_events", "Live analysis changes"],
  ["get_stock_forecast", "Model forecast"],
  ["get_event_impacts", "Headlines linked by a rule"],
  ["get_company_announcements", "Company announcements"],
  ["get_stock_timeline", "What happened to a stock"],
  ["get_forecast_scorecard", "Forecast track record"],
  ["list_audit_log", "Alert changes"],
])("names %s in plain words and never takes it for a trade", (name, title) => {
  expect(toolTitle(name)).toBe(title);
  expect(changesAccount(name)).toBe(false);
});

it("closes the command menu with Escape and sends a complete command with one Enter", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "/ma{Escape}");
  expect(screen.queryByRole("listbox")).toBeNull();
  await user.type(box(), "rket{Enter}");
  expect(chat.requests[0]?.message).toBe("/market");
});

it("puts a question from another panel in the box and does not send it", async () => {
  const chat = manualChat();
  const { unmount } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  act(() => useIntents.getState().askInChat("Why did ITC fall?"));
  expect(box()).toHaveValue("Why did ITC fall?");
  expect(box()).toHaveFocus();
  expect(chat.requests).toHaveLength(0);
  unmount();
  renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  expect(box()).toHaveValue("Why did ITC fall?");
});

it("offers questions for the chosen stock and says what works without a key", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, {
    streamChat: chat.streamChat,
    getServices: async () => services("commands"),
  });
  expect(await screen.findByText(/No AI model is connected/)).not.toHaveTextContent(
    /_API_KEY|\.env/,
  );
  await user.click(screen.getByRole("button", { name: "What speaks for and against TCS?" }));
  expect(chat.requests[0]?.message).toBe("What speaks for and against TCS?");
});

it("opens an earlier chat and starts a new one", async () => {
  const time = "2026-12-21T09:00:00Z";
  const { user } = renderPanel(<ChatPanel />, {
    listConversations: async () => [{ id: "c9", title: "Old", created_at: time, updated_at: time }],
    getConversation: async () => ({
      id: "c9",
      title: "Old",
      messages: [
        { id: "a", role: "user", content: "Hello", tool_calls: [], created_at: time },
        { id: "b", role: "assistant", content: "Welcome back", tool_calls: [], created_at: time },
      ],
    }),
  });
  await user.click(screen.getByRole("button", { name: "History" }));
  await user.click(await screen.findByRole("menuitem", { name: /Old/ }));
  expect(await log().findByText("Welcome back")).toBeVisible();
  expect(useChatStore.getState().conversationId).toBe("c9");
  await user.click(screen.getByRole("button", { name: "New chat" }));
  expect(log().queryByText("Welcome back")).toBeNull();
  expect(useChatStore.getState().conversationId).toBeNull();
});

const savedChat = (id: string): Conversation => ({
  id,
  title: "Old",
  messages: [
    { id: "a", role: "user", content: "Hello", tool_calls: [], created_at: "2026-12-21" },
    { id: "b", role: "assistant", content: "Kept", tool_calls: [], created_at: "2026-12-21" },
  ],
});
/** What a reload does: the page forgets, the tab's storage does not. */
const reload = () => act(() => useChatStore.setState(EMPTY_CHAT));

describe("after a reload", () => {
  it("shows the earlier chat and goes on with it", async () => {
    const chat = manualChat();
    const first = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
    await first.user.type(box(), "Hello{Enter}");
    await chat.emit({ type: "conversation", id: "c1" }, { type: "done", message_id: "b" });
    first.unmount();
    reload();
    const getConversation = vi.fn(async (id: string) => savedChat(id));
    const { user } = renderPanel(
      <StrictMode>
        <ChatPanel />
      </StrictMode>,
      { streamChat: chat.streamChat, getConversation },
    );
    expect(await log().findByText("Kept")).toBeVisible();
    await user.type(box(), "And now?{Enter}");
    expect(chat.requests.at(-1)).toEqual({ conversation_id: "c1", message: "And now?" });
  });

  it("stays empty after New chat", async () => {
    rememberChat("c1");
    const getConversation = vi.fn(async (id: string) => savedChat(id));
    const first = renderPanel(<ChatPanel />, { getConversation });
    await log().findByText("Kept");
    await first.user.click(screen.getByRole("button", { name: "New chat" }));
    first.unmount();
    reload();
    renderPanel(<ChatPanel />, { getConversation });
    expect(getConversation).toHaveBeenCalledTimes(1);
    expect(log().queryByText("Kept")).toBeNull();
  });

  it("forgets a chat that is gone, and says so when the backend is down", async () => {
    rememberChat("c1");
    const gone = renderPanel(<ChatPanel />, {
      getConversation: () => Promise.reject(new ApiError("not_found", "No such chat.", 404)),
    });
    await waitFor(() => expect(rememberedChat()).toBeNull());
    expect(screen.queryByRole("alert")).toBeNull();
    gone.unmount();
    rememberChat("c1");
    renderPanel(<ChatPanel />, {
      getConversation: () => Promise.reject(new ApiError("offline", "The backend is down.")),
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("The backend is down.");
    expect(rememberedChat()).toBe("c1");
  });

  it("lets a question asked meanwhile start its own chat", async () => {
    rememberChat("c1");
    const slow: { done?: (value: Conversation) => void } = {};
    const chat = manualChat();
    const { user } = renderPanel(<ChatPanel />, {
      streamChat: chat.streamChat,
      getConversation: () => new Promise<Conversation>((resolve) => (slow.done = resolve)),
    });
    await user.type(box(), "New one{Enter}");
    await chat.emit({ type: "conversation", id: "c2" });
    await act(async () => slow.done?.(savedChat("c1")));
    expect(chat.requests).toEqual([{ conversation_id: null, message: "New one" }]);
    expect(log().queryByText("Kept")).toBeNull();
    expect(rememberedChat()).toBe("c2");
  });
});

it("says nothing about a chat that failed to open after another one opened", async () => {
  const time = "2026-12-21T09:00:00Z";
  const slow: { fail?: (error: Error) => void } = {};
  const { user } = renderPanel(<ChatPanel />, {
    listConversations: async () =>
      ["Slow", "Quick"].map((id) => ({ id, title: id, created_at: time, updated_at: time })),
    getConversation: (id) =>
      id === "Slow"
        ? new Promise<Conversation>((_resolve, reject) => (slow.fail = reject))
        : Promise.resolve({ id, title: id, messages: [] }),
  });
  for (const name of [/Slow/, /Quick/]) {
    await user.click(screen.getByRole("button", { name: "History" }));
    await user.click(await screen.findByRole("menuitem", { name }));
  }
  await waitFor(() => expect(useChatStore.getState().conversationId).toBe("Quick"));
  await act(async () => slow.fail?.(new ApiError("timeout", "Too slow.")));
  expect(screen.queryByText("Too slow.")).toBeNull();
});

it("offers a way back down only when the reader has scrolled up", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "Hi{Enter}");
  const list = screen.getByRole("log");
  Object.defineProperties(list, {
    scrollHeight: { value: 1000, configurable: true },
    clientHeight: { value: 200, configurable: true },
  });
  list.scrollTop = 100;
  fireEvent.scroll(list);
  await chat.emit({ type: "token", text: "more" });
  expect(list.scrollTop).toBe(100);
  await user.click(screen.getByRole("button", { name: "Jump to latest" }));
  expect(list.scrollTop).toBe(1000);
  expect(screen.queryByRole("button", { name: "Jump to latest" })).toBeNull();
});

it("edits the last question and sends it in place of the first", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, { streamChat: chat.streamChat });
  await user.type(box(), "How is TCS?{Enter}");
  await chat.emit({ type: "conversation", id: "c1" }, { type: "done", message_id: "m1" });
  await user.click(screen.getByRole("button", { name: "Edit question" }));
  const edit = screen.getByRole("textbox", { name: "Your question" });
  await user.clear(edit);
  await user.type(edit, "How is INFY?{Enter}");
  expect(chat.requests.at(-1)).toEqual({
    conversation_id: "c1",
    message: "How is INFY?",
    replaces: "How is TCS?",
  });
  expect(log().queryByText("How is TCS?")).toBeNull();
});

const kept = { id: "f1", name: "notes.txt", media_type: "text/plain", size: 5 };

it("adds a file, sends it with the question and shows it on the question", async () => {
  const chat = manualChat();
  const { user } = renderPanel(<ChatPanel />, {
    streamChat: chat.streamChat,
    uploadAttachment: async () => kept,
    attachmentUrl: (id) => `/files/${id}`,
  });
  await user.upload(
    screen.getByLabelText("Add files", { selector: "input" }),
    new File(["hello"], "notes.txt", { type: "text/plain" }),
  );
  await user.click(await screen.findByRole("button", { name: "Send" }));
  expect(chat.requests).toEqual([
    { conversation_id: null, message: "See the attached files.", attachment_ids: ["f1"] },
  ]);
  expect(log().getByRole("link", { name: "notes.txt" })).toHaveAttribute("href", "/files/f1");
});

it("says why a file is not taken, without uploading it", async () => {
  const uploadAttachment = vi.fn();
  renderPanel(<ChatPanel />, { uploadAttachment });
  fireEvent.drop(box(), { dataTransfer: { files: [new File(["MZ"], "run.exe")] } });
  expect(await screen.findByRole("alert")).toHaveTextContent("run.exe");
  expect(uploadAttachment).not.toHaveBeenCalled();
});
