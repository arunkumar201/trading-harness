import { afterEach, describe, expect, it, vi } from "vitest";

import { type ApiError, isAbort } from "../client";
import { fakeBackend, json, META } from "./fake-backend";
import { createHttpApi } from "./index";

const apiWith = (route: Parameters<typeof fakeBackend>[0]) => {
  const backend = fakeBackend(route);
  return { ...backend, api: createHttpApi({ fetch: backend.fetch }) };
};

const failure = async (run: Promise<unknown>): Promise<ApiError> =>
  run.then(
    () => expect.fail("should have failed"),
    (error: unknown) => error as ApiError,
  );

afterEach(() => void vi.useRealTimers());

const plain = (body: string, status: number) => new Response(body, { status });

describe("errors", () => {
  it.each([
    [
      "the backend's own error",
      json({ error: { code: "no_data", message: "No bars." } }, 422),
      "no_data",
      422,
      /No bars/,
    ],
    [
      "401 with any code",
      json({ error: { code: "bad", message: "Token expired." } }, 401),
      "unauthorized",
      401,
      /expired/,
    ],
    ["401 with no body", plain("", 401), "unauthorized", 401, /Sign in/],
    ["a proxy with no backend", plain("", 500), "unreachable", 500, /isn't answering/],
    ["a bad gateway", plain("<html>", 502), "unreachable", 502, /isn't answering/],
    ["a crash", plain("Internal Server Error", 500), "server_error", 500, /ran into a problem/],
    ["a page instead of JSON", plain("<html>", 200), "bad_response", 200, /can't read/],
    ["the wrong shape", json({ services: "none" }), "bad_response", 200, /field services/],
    ["null", json(null), "bad_response", 200, /can't read/],
    ["a dropped connection", new TypeError("fetch failed"), "unreachable", 0, /isn't answering/],
  ])("maps %s", async (_, reply, code, status, message) => {
    const { api } = apiWith(() => reply);
    const error = await failure(api.getServices());
    expect(error).toMatchObject({ name: "ApiError", code, status });
    expect(error.message).toMatch(message);
  });

  it("keeps an abort as an AbortError, before and during a call", async () => {
    const { api, calls } = apiWith(() => "hang");
    const controller = new AbortController();
    const running = failure(api.getOverview({ signal: controller.signal }));
    controller.abort();
    expect(isAbort(await running)).toBe(true);
    expect(isAbort(await failure(api.getOverview({ signal: controller.signal })))).toBe(true);
    expect(calls).toHaveLength(1);
  });

  it("gives up after 20 seconds, and after 120 for a backtest", async () => {
    vi.useFakeTimers();
    const { api } = apiWith(() => "hang");
    const settled = vi.fn();
    const read = failure(api.getServices());
    const order = failure(api.cancelOrder("1"));
    const backtest = failure(api.startBacktest({} as never)).finally(settled);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(await read).toMatchObject({ code: "timeout" });
    expect((await order).message).toMatch(/may still have gone through/);
    await vi.advanceTimersByTimeAsync(99_000);
    expect(settled).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1000);
    expect(await backtest).toMatchObject({ code: "timeout" });
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("requests", () => {
  const order = {
    id: "o1",
    symbol: "TCS",
    side: "BUY",
    quantity: 1,
    filled_quantity: 0,
    order_type: "MARKET",
    status: "REJECTED",
    average_price: null,
    charges: "0.00",
    reason: "Kill switch is on.",
    placed_at: "2026-12-21T04:00:00Z",
    filled_at: null,
    extra: "ignored",
  };

  it("sends only the order fields the backend knows, and fills in missing prices", async () => {
    const { api, calls } = apiWith(() => json(order));
    const ticket = {
      symbol: "TCS",
      side: "BUY",
      quantity: 1,
      order_type: "MARKET",
      price: null,
      trigger_price: null,
      client_order_id: "c1",
    } as const;
    const placed = await api.placeOrder({ ...ticket, note: "x" } as typeof ticket);
    expect(placed).toMatchObject({ status: "REJECTED", price: null, trigger_price: null });
    expect(placed).not.toHaveProperty("extra");
    expect(calls[0]).toMatchObject({ method: "POST", path: "/api/v1/paper/orders", body: ticket });
    expect(calls[0]?.body).not.toHaveProperty("note");
    expect(calls[0]?.init.credentials).toBe("include");
  });

  it("confirms a draft by its id and the hash that was shown, and passes on why it can't", async () => {
    const expired = { error: { code: "draft_expired", message: "This draft has expired." } };
    const replies = [json(order), json(expired, 410)];
    const { api, calls } = apiWith(() => replies.shift() ?? json({}, 404));
    expect(await api.confirmDraft("a/b", "h1")).toMatchObject({ id: "o1", status: "REJECTED" });
    expect(calls[0]).toMatchObject({
      method: "POST",
      path: "/api/v1/paper/drafts/a%2Fb/confirm",
      body: { draft_hash: "h1" },
    });
    expect(await failure(api.confirmDraft("d", "h1"))).toMatchObject({
      code: "draft_expired",
      status: 410,
    });
    expect(await failure(api.confirmDraft("d", "h1"))).toMatchObject({ status: 404 });
  });

  it("changes an order and resets the account with only what was asked", async () => {
    const { api, calls } = apiWith(() => json(order));
    await api.modifyOrder("a/b", { price: "101.5" });
    await failure(api.resetAccount("250000", "A new plan"));
    expect(calls).toMatchObject([
      { method: "PATCH", path: "/api/v1/paper/orders/a%2Fb", body: { price: "101.5" } },
      {
        method: "POST",
        path: "/api/v1/paper/reset",
        body: { starting_cash: "250000", reason: "A new plan" },
      },
    ]);
  });

  it("escapes ids and keeps the event limit in range", async () => {
    const events = {
      events: [],
      meta: { source: "x", as_of: null, health: "ok", synthetic: false },
    };
    const { api, paths } = apiWith(({ path }) => json(path.includes("events") ? events : order));
    await api.cancelOrder("a/b?c");
    await api.getEvents(500);
    await api.getEvents(0);
    expect(paths()).toEqual([
      "/api/v1/paper/orders/a%2Fb%3Fc",
      "/api/v1/intelligence/events?limit=100",
      "/api/v1/intelligence/events?limit=1",
    ]);
  });

  it("sends only the event filters that are set", async () => {
    const meta = { source: "x", as_of: null, health: "ok", synthetic: false };
    const { api, paths } = apiWith(() => json({ events: [], meta }));
    await api.getEvents(9, { symbols: ["TCS", "M&M"], severity: "high", category: undefined });
    await api.getEvents(9, { sector: "Oil Gas & Fuels", category: "economic" });
    expect(paths()).toEqual([
      "/api/v1/intelligence/events?limit=9&severity=high&symbols=TCS%2CM%26M",
      "/api/v1/intelligence/events?limit=9&sector=Oil+Gas+%26+Fuels&category=economic",
    ]);
  });

  it("never assumes data is real when the backend does not say", async () => {
    const { synthetic: _, ...meta } = META;
    const { api } = apiWith(() => json({ instruments: [], meta }));
    expect(await failure(api.listInstruments())).toMatchObject({
      code: "bad_response",
      message: expect.stringContaining("meta.synthetic") as string,
    });
  });

  it("shows event kinds it does not know as other and unknown", async () => {
    const event = {
      id: "1",
      title: "T",
      category: "space",
      severity: "extreme",
      source: "s",
      available_at: "2026-12-22T05:00:00Z",
      linked_stocks: 1,
      impacts: [{ symbol: "NSE:TCS", direction: "sideways", strength: "huge", reason: "R" }],
    };
    const meta = { source: "x", as_of: null, health: "ok", synthetic: false };
    const { api } = apiWith(() => json({ events: [event], meta }));
    expect((await api.getEvents(10)).events[0]).toMatchObject({
      category: "other",
      severity: "unknown",
      url: null,
      impacts: [
        { symbol: "TCS", direction: "unclear", strength: "low", reason: "R", source_url: null },
      ],
    });
  });
});

describe("users and limits", () => {
  const asha = { name: "asha", role: "viewer", created_at: "2026-12-01T00:00:00Z" };
  const limits = {
    version: 3,
    max_order_value: "200000.00",
    max_quantity: 100000,
    max_position_pct: 25,
    max_sector_pct: 50,
    max_gross_exposure_pct: 100,
    max_open_positions: 10,
    max_daily_loss: "30000.00",
    max_drawdown_pct: 20,
    price_collar_pct: 10,
    circuit_band_pct: 20,
    tick_size: "0.05",
    max_price_age_sessions: 1,
    max_orders_per_second: 5,
    max_auto_fills_per_strategy: 20,
    instrument_rules: { INFY: { tradable: false, lot_size: 1 } },
    a_newer_limit: 7,
  };

  it("lists, adds, changes and removes users", async () => {
    const { api, calls } = apiWith(({ method, path }) => {
      if (method === "GET") return json({ users: [asha] });
      if (method === "DELETE") return new Response(null, { status: 204 });
      return json(path.endsWith("asha") ? { ...asha, role: "trader" } : asha);
    });
    expect(await api.listUsers()).toEqual([
      // What a backend from before these fields leaves out.
      {
        ...asha,
        email: null,
        disabled: false,
        must_change_password: false,
        two_step: false,
        last_login_at: null,
        sessions: 0,
      },
    ]);
    await api.addUser({ name: "asha", role: "viewer", password: "a long password" });
    expect(await api.changeUser("asha", { role: "trader" })).toMatchObject({ role: "trader" });
    await api.removeUser("asha");
    await api.signOutUser("asha");
    await api.resetTwoStep("asha");
    expect(calls.map(({ method, path, body }) => [method, path, body])).toEqual([
      ["GET", "/api/v1/users", undefined],
      [
        "POST",
        "/api/v1/users",
        { name: "asha", role: "viewer", password: "a long password", temporary: true, email: null },
      ],
      ["PATCH", "/api/v1/users/asha", { role: "trader" }],
      ["DELETE", "/api/v1/users/asha", undefined],
      ["DELETE", "/api/v1/users/asha/sessions", undefined],
      ["DELETE", "/api/v1/users/asha/two-step", undefined],
    ]);
  });

  it("sends back every limit, also one that it doesn't know", async () => {
    const { api, calls } = apiWith(() => json({ limits }));
    const read = await api.getLimits();
    await api.setLimits({ ...read, max_open_positions: 5 }, "Smaller");
    expect(calls[0]).toMatchObject({ method: "GET", path: "/api/v1/paper/account" });
    expect(calls[1]).toMatchObject({ method: "POST", path: "/api/v1/paper/limits" });
    expect(calls[1]?.body).toEqual({
      limits: { ...limits, max_open_positions: 5 },
      reason: "Smaller",
    });
  });
});

describe("session", () => {
  it("sends the password once, exactly as typed, and keeps it nowhere", async () => {
    const { api, calls } = apiWith(() => new Response(null, { status: 204 }));
    await api.signIn(" pass word ");
    expect(calls).toHaveLength(1);
    expect(calls[0]).toMatchObject({
      method: "POST",
      path: "/api/v1/session",
      body: { password: " pass word " },
    });
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("pass word");
  });

  it("explains a wrong password and too many tries", async () => {
    const wait = { error: { code: "too_many_requests", message: "Wait 5 minutes." } };
    const replies = [json({}, 401), json(wait, 429), json({}, 429), json({}, 401)];
    const { api } = apiWith(() => replies.shift() ?? json({}));
    expect((await failure(api.signIn("wrong"))).message).toMatch(/password wasn't accepted/);
    expect((await failure(api.signIn("wrong"))).message).toBe("Wait 5 minutes.");
    expect((await failure(api.signIn("wrong"))).message).toMatch(/Too many.*Wait a moment/);
    expect((await failure(api.signIn("wrong", "asha"))).message).toMatch(/That name or password/);
  });

  it("sends the name of a person with a login of their own", async () => {
    const { api, calls } = apiWith(() => new Response(null, { status: 204 }));
    await api.signIn("secret", "asha");
    expect(calls[0]?.body).toEqual({ name: "asha", password: "secret" });
  });

  it("says when a code has to follow, and keeps a wrong code apart from a session that ended", async () => {
    const wrong = { error: { code: "wrong_code", message: "That code isn't right." } };
    const late = { error: { code: "unauthorized", message: "Enter your password again." } };
    const replies = [json({ next: "code" }, 202), json(wrong, 401), json(late, 401)];
    const { api, calls } = apiWith(() => replies.shift() ?? new Response(null, { status: 204 }));
    expect(await api.signIn("secret", "asha")).toBe("code");
    expect(await failure(api.signInWithCode("000000"))).toMatchObject({ code: "wrong_code" });
    expect(await failure(api.signInWithCode("123456"))).toMatchObject({ code: "unauthorized" });
    await api.signInWithCode("654321");
    expect(calls[1]).toMatchObject({ path: "/api/v1/session/code", body: { code: "000000" } });
  });

  it("tells the backend when nobody is at the screen", async () => {
    vi.useFakeTimers();
    const sent: (string | null)[] = [];
    const api = createHttpApi({
      fetch: async (_, init) => {
        sent.push(new Headers(init?.headers).get("X-User-Idle"));
        return json({ required: false, authenticated: false });
      },
    });
    window.dispatchEvent(new Event("pointermove"));
    await api.getSession();
    vi.advanceTimersByTime(61_000);
    await api.getSession();
    window.dispatchEvent(new Event("keydown"));
    await api.getSession();
    vi.useRealTimers();
    expect(sent).toEqual([null, "1", null]);
  });

  it("reads whether a sign-in is needed, and who is signed in", async () => {
    const session = { required: true, authenticated: true, role: "trader", name: "asha" };
    const { api, paths } = apiWith(() => json(session));
    expect(await api.getSession()).toEqual({
      ...session,
      next: null,
      setup: null,
      seconds_left: null,
      idle_seconds_left: null,
      organisation: null,
      operator: false,
      company: false,
    });
    expect(paths()).toEqual(["/api/v1/session"]);
  });

  // The endpoint is always open, so a backend that answers 401 is an older one that wants a token.
  it.each([404, 401])("needs no sign-in from a backend that has none (%i)", async (status) => {
    const { api } = apiWith(() => json({}, status));
    expect(await api.getSession()).toMatchObject({ required: false });
  });

  it("signs out, also when the session is over, and says when it did not", async () => {
    const replies = [new Response(null, { status: 204 }), json({}, 401), json({}, 500)];
    const { api } = apiWith(() => replies.shift() ?? json({}));
    await api.signOut();
    await api.signOut();
    expect(await failure(api.signOut())).toMatchObject({ status: 500 });
  });
});
