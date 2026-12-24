import { expect, it } from "vitest";

import { isAbort, type HarnessApi } from "../../client";
import { readDraft } from "../../order-draft";
import type { ChatEvent } from "../../types";
import { DRAFT_LIFE_MS } from "../account/drafts";
import { testApi, testClock, TUESDAY } from "../testing";
import { parseCommand } from "./parse";

async function ask(api: HarnessApi, message: string, conversation_id: string | null = null) {
  const events: ChatEvent[] = [];
  for await (const event of api.streamChat({ conversation_id, message })) events.push(event);
  const text = events.map((event) => (event.type === "token" ? event.text : "")).join("");
  const end = events.find((event) => event.type === "tool_end");
  const start = events.find((event) => event.type === "conversation");
  return { events, text, end, id: start?.id ?? "" };
}

it.each([
  ["/market", "get_market_overview"],
  ["/price tcs", "get_price_history"],
  ["quote RELIANCE", "get_quote"],
  ["/quote tcs", "get_quote"],
  ["/forecast nse:tcs", "get_stock_forecast"],
  ["/backtest momentum", "run_backtest"],
  ["/portfolio", "get_paper_account"],
  ["/buy RELIANCE 5", "draft_paper_order"],
  ["/news", "get_world_events"],
])("answers %s with %s and streams the words", async (message, tool) => {
  const { events, end, text } = await ask(testApi(), message);
  expect(events[0]?.type).toBe("conversation");
  expect(events[1]).toMatchObject({ type: "tool_start", name: tool });
  expect(end).toMatchObject({ name: tool, ok: true, result: { synthetic: true } });
  expect(events.filter(({ type }) => type === "token").length).toBeGreaterThan(1);
  expect(events.at(-1)?.type).toBe("done");
  expect(text.length).toBeGreaterThan(20);
});

async function draft(api: HarnessApi, message: string) {
  const { end } = await ask(api, message);
  const made = end?.type === "tool_end" && end.ok ? readDraft(end.result.data["draft"]) : null;
  return made ?? expect.fail("no draft");
}

it("drafts an order and changes nothing until it is confirmed, then places it once", async () => {
  const api = testApi();
  const before = await api.getAccount();
  const made = await draft(api, "/buy LT 3 limit 100");
  expect(made).toMatchObject({
    ticket: { symbol: "LT", side: "BUY", quantity: 3, order_type: "LIMIT", price: "100" },
    estimated_value: "300.00",
    estimated_charges: "0.36",
    expires_at: new Date(TUESDAY + DRAFT_LIFE_MS).toISOString(),
  });
  expect(await api.getAccount()).toEqual(before);

  const [first, again] = await Promise.all([
    api.confirmDraft(made.id, made.draft_hash),
    api.confirmDraft(made.id, made.draft_hash),
  ]);
  expect(first).toMatchObject({ symbol: "LT", quantity: 3, price: "100.00", status: "OPEN" });
  expect(again).toEqual(first);
  expect((await api.getAccount()).orders).toHaveLength(before.orders.length + 1);

  expect((await ask(api, `/cancel ${first.id.toLowerCase()}`)).text).toMatch(/cancelled/);
  expect((await api.getAccount()).orders[0]?.status).toBe("CANCELLED");
});

it("makes no draft of an order that would be refused, and says why", async () => {
  const { end, text } = await ask(testApi(), "/sell LT 3");
  expect(end).toMatchObject({ ok: false });
  expect(text).toMatch(/You hold no LT/);
});

it("refuses a confirmed draft while the kill switch is on", async () => {
  const api = testApi();
  const { id, draft_hash } = await draft(api, "/buy LT 3");
  await api.setKillSwitch(true, "Stop");
  expect(await api.confirmDraft(id, draft_hash)).toMatchObject({
    status: "REJECTED",
    reason: expect.stringMatching(/kill switch is on/),
  });
});

it("lets a draft expire, but still gives back an order that was placed in time", async () => {
  const clock = testClock();
  const api = testApi({ now: clock.now });
  const late = await draft(api, "/buy LT 3");
  const inTime = await draft(api, "/buy LT 2");
  const order = await api.confirmDraft(inTime.id, inTime.draft_hash);
  clock.forward(DRAFT_LIFE_MS);
  await expect(api.confirmDraft(late.id, late.draft_hash)).rejects.toMatchObject({ status: 410 });
  expect((await api.confirmDraft(inTime.id, inTime.draft_hash)).id).toBe(order.id);
  await expect(api.confirmDraft("gone", "h")).rejects.toMatchObject({ status: 404 });
});

it("refuses a draft that is not the order that was shown", async () => {
  const api = testApi();
  const { id } = await draft(api, "/buy LT 3");
  const other = await draft(api, "/buy LT 4");
  await expect(api.confirmDraft(id, other.draft_hash)).rejects.toMatchObject({
    code: "draft_changed",
    status: 409,
  });
});

const reload = () => testApi({ storage: localStorage });

it("keeps drafts over a reload, still for one order each", async () => {
  const { id, draft_hash } = await draft(reload(), "/buy LT 3");
  const order = await reload().confirmDraft(id, draft_hash);
  expect((await reload().confirmDraft(id, draft_hash)).id).toBe(order.id);
});

it("gives a forecast with its track record", async () => {
  const { text } = await ask(testApi(), "/forecast TCS");
  expect(text).toMatch(/TCS over 5 sessions: \d+\.\d\d% chance of a gain/);
  expect(text).toMatch(/\d+ of its [\d,]+ finished forecasts were right/);
  expect(text).toMatch(/The track record is too short/);
  expect(text).toMatch(/not proven/);
  expect(text).not.toMatch(/expected profit|guaranteed/i);
  expect((await ask(testApi(), "/forecast")).text).toMatch(/Name a stock/);
});

it("says what went wrong when a tool fails", async () => {
  const { end, text } = await ask(testApi(), "/price NOPE");
  expect(end).toMatchObject({ ok: false, error: "NOPE is not in the sample market." });
  expect(text).toMatch(/did not work/);
});

it("explains what free chat needs and lists the commands", async () => {
  const { text, end } = await ask(testApi(), "should I buy TCS?");
  expect(end).toBeUndefined();
  expect(text).toMatch(/with an AI model connected/);
  expect(text).toMatch(/\/portfolio/);
  expect((await ask(testApi(), "/services")).text).toMatch(/Paper trading/);
});

it.each([
  "/buy",
  "/buy TCS",
  "/buy TCS ten",
  "/buy TCS 10 1200",
  "/buy TCS 10 limit",
  "/sell TCS 1 limit x",
])("does not trade on %s", (message) => expect(parseCommand(message).kind).toBe("wrong"));

it.each(["/analyze TCS", "/scan", "/replay momentum"])(
  "says that %s needs the full app",
  async (message) => {
    const { end, text } = await ask(testApi(), message);
    expect(end).toBeUndefined();
    expect(text).toMatch(/needs the full app/);
  },
);

it("reads orders with a limit and grouped digits", () => {
  expect(parseCommand(" /BUY tcs 1,000 LIMIT 3,250.50 ")).toEqual({
    kind: "order",
    side: "BUY",
    symbol: "TCS",
    quantity: 1000,
    limit: 3250.5,
  });
  expect(parseCommand("/dance").kind).toBe("wrong");
});

it("keeps conversations, also after a reload", async () => {
  const api = testApi({ storage: localStorage });
  const { id, text } = await ask(api, "/market");
  await ask(api, "/news", id);
  await ask(api, "/help");
  const again = testApi({ storage: localStorage });
  expect((await again.listConversations()).map(({ title }) => title)).toEqual(["/help", "/market"]);
  const { messages } = await again.getConversation(id);
  expect(messages.map(({ role }) => role)).toEqual(["user", "assistant", "user", "assistant"]);
  expect(messages[1]).toMatchObject({
    content: text,
    tool_calls: [{ name: "get_market_overview" }],
  });
  await expect(ask(api, "/help", "gone")).rejects.toMatchObject({
    code: "conversation_not_found",
  });
});

it("stops in the middle and keeps what was done", async () => {
  const api = testApi();
  const control = new AbortController();
  let id = "";
  const run = async () => {
    const request = { conversation_id: null, message: "/buy ITC 5" };
    for await (const event of api.streamChat(request, { signal: control.signal })) {
      if (event.type === "conversation") id = event.id;
      if (event.type === "tool_end") control.abort();
    }
  };
  await expect(run()).rejects.toSatisfy(isAbort);
  const { messages } = await api.getConversation(id);
  expect(messages[1]?.tool_calls[0]?.name).toBe("draft_paper_order");
});

it("reads a stock written with its exchange in front", () => {
  expect(parseCommand("/price nse:tcs")).toMatchObject({ symbol: "TCS" });
  expect(parseCommand("/buy bse:tcs 1")).toMatchObject({ symbol: "BSE:TCS" });
});
