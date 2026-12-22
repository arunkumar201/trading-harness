import { expect, it } from "vitest";

import { isAbort, type HarnessApi } from "../../client";
import type { ChatEvent } from "../../types";
import { testApi } from "../testing";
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
  ["/backtest momentum", "run_backtest"],
  ["/portfolio", "get_paper_account"],
  ["/buy RELIANCE 5", "place_paper_order"],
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

it("trades on the same paper account as the ticket", async () => {
  const api = testApi();
  const { text } = await ask(api, "/buy LT 3 limit 100");
  const [order] = (await api.getAccount()).orders;
  expect(order).toMatchObject({ symbol: "LT", quantity: 3, price: 100, status: "OPEN" });
  expect(text).toContain(order?.id);
  expect((await ask(api, `/cancel ${order?.id.toLowerCase()}`)).text).toMatch(/cancelled/);
  expect((await api.getAccount()).orders[0]?.status).toBe("CANCELLED");
  expect((await ask(api, "/sell LT 3")).text).toMatch(/refused.*You hold no LT/);
});

it("says what went wrong when a tool fails", async () => {
  const { end, text } = await ask(testApi(), "/price NOPE");
  expect(end).toMatchObject({ ok: false, error: "NOPE is not in the sample market." });
  expect(text).toMatch(/did not work/);
});

it("explains what free chat needs and lists the commands", async () => {
  const { text, end } = await ask(testApi(), "should I buy TCS?");
  expect(end).toBeUndefined();
  expect(text).toMatch(/Gemini key/);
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
  expect(messages[1]?.tool_calls[0]?.name).toBe("place_paper_order");
});
