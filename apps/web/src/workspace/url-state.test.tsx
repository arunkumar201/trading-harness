import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import { toKey } from "@/lib/instrument";
import { renderPanel, signedInAs } from "@/test/render";

import { closePalette } from "./palette-store";
import { useIntents, usePreferences } from "./preferences";
import { Workspace } from "./workspace";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

const setWide = (matches: boolean) =>
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: matches && query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );

const sample = () => createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
const params = () => Object.fromEntries(new URLSearchParams(window.location.search));
const tab = (name: string) => screen.getByRole("tab", { name });
/** A place at the foot of a narrow window. */
const place = (name: string) =>
  within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name });
/** A tab opens with the focus. jsdom has no layout, so a press lands on the handle that resizes. */
const openTab = (name: string) => act(() => tab(name).focus());
const { getState: preferences } = usePreferences;

/** Opens the workspace at an address and waits until the stock and the rest are settled. */
async function openAt(search: string, methods: Partial<HarnessApi> = {}, wide = true) {
  setWide(wide);
  // Pushed, because that drops what an earlier test left to go forward to.
  window.history.pushState(null, "", `/${search}`);
  const result = renderPanel(<Workspace onSignedOut={() => {}} />, { ...sample(), ...methods });
  await waitFor(() => {
    expect(params()).toHaveProperty("dock");
    expect(toKey(params()["symbol"] ?? "")).toBe(preferences().symbol);
  });
  return result;
}

/** Back or Forward, until the page has moved. */
async function go(by: -1 | 1) {
  await act(async () => {
    const moved = new Promise((done) => window.addEventListener("popstate", done, { once: true }));
    window.history.go(by);
    await moved;
  });
}

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  useIntents.setState(useIntents.getInitialState(), true);
  closePalette();
});

describe("a pasted link", () => {
  it("opens the whole view, over what this browser remembers", async () => {
    usePreferences.setState({ symbol: "INFY", timeframe: "1w", dockTab: "orders" });
    await openAt("?symbol=TCS&interval=15m&left=screener&dock=news&news=announcements");
    expect(preferences()).toMatchObject({ symbol: "TCS", timeframe: "15m" });
    expect(tab("Screener")).toHaveAttribute("aria-selected", "true");
    expect(tab("News")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("radio", { name: "Announcements" })).toBeChecked();
  });

  it("writes out what this browser remembers, so that the address can be passed on", async () => {
    usePreferences.setState({ symbol: "INFY", timeframe: "1w", dockTab: "orders" });
    const push = vi.spyOn(window.history, "pushState");
    await openAt("");
    expect(params()).toEqual({
      symbol: "INFY",
      interval: "1w",
      left: "watchlist",
      dock: "orders",
      right: "predictions",
    });
    // Only the one of the test itself, which opened the page.
    expect(push).toHaveBeenCalledOnce();
  });

  it.each([
    ["BSE:TCS", "BSE:TCS"],
    ["M%26M", "M&M"],
    ["tcs", "TCS"],
    ["NSE:TCS", "TCS"],
  ])("takes the stock %s", async (written, symbol) => {
    await openAt(`?symbol=${written}`);
    expect(preferences().symbol).toBe(symbol);
  });
});

describe("a wrong value", () => {
  it.each([
    "?symbol=NOSUCH",
    "?symbol=%3Cscript%3Ealert(1)%3C%2Fscript%3E",
    `?symbol=${"A".repeat(5000)}`,
    "?symbol=..%2F..%2Fapi",
    "?symbol=",
    "?symbol=%E0%A4%A",
  ])("ignores a stock this market doesn't have: %.40s", async (search) => {
    await openAt(search);
    expect(params()["symbol"]).toBe("RELIANCE");
    expect(preferences().symbol).toBe("RELIANCE");
    expect(localStorage.getItem("harness.preferences") ?? "").not.toMatch(/NOSUCH|script|AAAA|api/);
  });

  it("falls back for the interval, the tabs and the runs", async () => {
    await openAt(
      "?interval=2y&left=__proto__&dock=constructor&panel=nowhere&backtest=..%2Fx&research=%00",
    );
    await waitFor(() =>
      expect(params()).toMatchObject({ interval: "1d", left: "watchlist", dock: "positions" }),
    );
    expect(preferences()).toMatchObject({ timeframe: "1d" });
    expect(tab("Watchlist")).toHaveAttribute("aria-selected", "true");
    expect(tab("Positions")).toHaveAttribute("aria-selected", "true");
    expect(useIntents.getState()).toMatchObject({ backtestId: null, researchId: null });
  });

  it("keeps the stock of the address while the list of stocks can't be had", async () => {
    setWide(true);
    window.history.replaceState(null, "", "/?symbol=TCS");
    renderPanel(<Workspace onSignedOut={() => {}} />, {
      ...sample(),
      listInstruments: () => Promise.reject(new ApiError("unreachable", "No answer.")),
    });
    await waitFor(() => expect(params()).toHaveProperty("dock"));
    expect(params()["symbol"]).toBe("TCS");
    expect(preferences().symbol).toBe("RELIANCE");
  });

  it("does not loop over a kept tab that this version doesn't have", async () => {
    usePreferences.setState({ dockTab: "gone" as "news" });
    setWide(true);
    renderPanel(<Workspace onSignedOut={() => {}} />, sample());
    await waitFor(() => expect(params()).toHaveProperty("left", "watchlist"));
    expect(params()).not.toHaveProperty("dock");
    expect(tab("Positions")).toHaveAttribute("aria-selected", "true");
  });
});

describe("Back and Forward", () => {
  it("step through stocks and tabs, and leave no step for the interval", async () => {
    await openAt("");
    act(() => preferences().setSymbol("TCS"));
    await waitFor(() => expect(params()["symbol"]).toBe("TCS"));
    openTab("Orders");
    await waitFor(() => expect(params()["dock"]).toBe("orders"));
    act(() => preferences().setTimeframe("5m"));
    await waitFor(() => expect(params()["interval"]).toBe("5m"));
    openTab("Screener");
    await waitFor(() => expect(params()["left"]).toBe("screener"));

    await go(-1);
    expect(tab("Watchlist")).toHaveAttribute("aria-selected", "true");
    expect(preferences()).toMatchObject({ symbol: "TCS", timeframe: "5m" });
    await go(-1);
    expect(tab("Positions")).toHaveAttribute("aria-selected", "true");
    expect(preferences().symbol).toBe("TCS");
    await go(-1);
    expect(preferences().symbol).toBe("RELIANCE");
    await go(1);
    expect(preferences().symbol).toBe("TCS");
    await go(1);
    expect(tab("Orders")).toHaveAttribute("aria-selected", "true");
  });

  it("add no step for a stock or tab that is open already", async () => {
    await openAt("?symbol=TCS&dock=news");
    const entries = window.history.length;
    act(() => {
      preferences().setSymbol("TCS");
      useIntents.getState().openPanel("news");
    });
    await act(() => new Promise((done) => setTimeout(done, 120)));
    expect(window.history.length).toBe(entries);
  });

  it("opens another panel's backtest in one step, and goes back from it", async () => {
    await openAt("");
    const entries = window.history.length;
    act(() => useIntents.getState().openBacktest("b-1"));
    await waitFor(() => expect(params()).toMatchObject({ dock: "backtests", backtest: "b-1" }));
    expect(window.history.length).toBe(entries + 1);
    await go(-1);
    expect(tab("Positions")).toHaveAttribute("aria-selected", "true");
    expect(useIntents.getState().backtestId).toBeNull();
  });
});

describe("a link from before a panel moved", () => {
  it.each([
    ["?dock=risk", "limits", "Limits"],
    ["?dock=performance", "performance", "Performance"],
  ])("opens the view of Positions for %s", async (search, portfolio, view) => {
    await openAt(search);
    await waitFor(() => expect(params()).toMatchObject({ dock: "positions", portfolio }));
    expect(tab("Positions")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("radio", { name: view })).toBeChecked();
  });

  it("opens the same view in a narrow window", async () => {
    await openAt("?panel=risk", {}, false);
    await waitFor(() =>
      expect(params()).toMatchObject({ panel: "positions", portfolio: "limits" }),
    );
    expect(tab("Positions")).toHaveAttribute("aria-selected", "true");
  });

  it("opens the AI view, and leaves a tab open under the chart", async () => {
    usePreferences.setState({ rightTab: "chat" });
    await openAt("?dock=predictions");
    expect(tab("AI view")).toHaveAttribute("aria-selected", "true");
    await waitFor(() => expect(params()).toMatchObject({ dock: "positions" }));
  });
});

describe("hidden sections", () => {
  it("are in the address, and a link hides the same ones", async () => {
    await openAt("?hide=movers,nonsense");
    expect(screen.queryByRole("region", { name: "Movers" })).toBeNull();
    await waitFor(() => expect(params()["hide"]).toBe("movers"));
    // Asking for a hidden panel brings its section back.
    act(() => useIntents.getState().openPanel("movers"));
    expect(screen.getByRole("region", { name: "Movers" })).toBeVisible();
    await waitFor(() => expect(params()).not.toHaveProperty("hide"));
  });
});

describe("an open run", () => {
  it.each([
    ["backtest", "backtestId", "backtests"],
    ["research", "researchId", "research"],
  ] as const)("is restored for %s", async (param, field, dock) => {
    await openAt(`?dock=${dock}&${param}=run_1-a`);
    expect(useIntents.getState()[field]).toBe("run_1-a");
    act(() => useIntents.setState({ [field]: "run_2" }));
    await waitFor(() => expect(params()[param]).toBe("run_2"));
  });
});

describe("a narrow window", () => {
  it("opens the panel of the address, and steps back through panels", async () => {
    const { user } = await openAt("?panel=news", {}, false);
    expect(tab("News")).toHaveAttribute("aria-selected", "true");
    // Presses within 50 ms count as one step, and only a test is that fast.
    await user.click(tab("Research"));
    await waitFor(() => expect(params()["panel"]).toBe("research"));
    await user.click(place("Portfolio"));
    await waitFor(() => expect(params()["panel"]).toBe("positions"));
    await user.click(tab("Orders"));
    await waitFor(() => expect(params()).toMatchObject({ panel: "orders", dock: "orders" }));
    // One press, one step: the stock and the chart in front of it.
    act(() => preferences().setSymbol("TCS"));
    await waitFor(() => expect(params()).toMatchObject({ symbol: "TCS" }));
    expect(place("Chart")).toHaveAttribute("aria-current", "page");
    await go(-1);
    expect(tab("Orders")).toHaveAttribute("aria-selected", "true");
    expect(preferences().symbol).toBe("RELIANCE");
    await go(-1);
    expect(tab("Positions")).toHaveAttribute("aria-selected", "true");
    await go(-1);
    expect(tab("Research")).toHaveAttribute("aria-selected", "true");
  });

  it("opens the chart for a panel that doesn't exist", async () => {
    await openAt("?panel=toString", {}, false);
    expect(place("Chart")).toHaveAttribute("aria-current", "page");
  });

  it("gives a wide window the same panel", async () => {
    await openAt("?panel=screener");
    expect(tab("Screener")).toHaveAttribute("aria-selected", "true");
    await waitFor(() => expect(params()).not.toHaveProperty("panel"));
  });
});

describe("the admin panel in the address", () => {
  it.each([
    ["dock", true, "viewer", "Positions"],
    ["dock", true, "trader", "Positions"],
    ["panel", false, "trader", "Chart"],
  ] as const)("by %s, wide %s, gives a %s %s", async (param, wide, role, shown) => {
    const listUsers = vi.fn(async () => []);
    await openAt(`?${param}=admin`, { ...signedInAs(role), listUsers }, wide);
    await screen.findByText(`asha, ${role}`);
    if (wide) expect(tab(shown)).toHaveAttribute("aria-selected", "true");
    else expect(place(shown)).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("tab", { name: "Admin" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(listUsers).not.toHaveBeenCalled();
  });

  it("opens for an admin", async () => {
    await openAt("?dock=admin", { ...signedInAs("admin"), listUsers: async () => [] });
    expect(await screen.findByRole("tab", { name: "Admin" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });
});

it("never puts the order ticket or the chat in the address", async () => {
  const { user } = await openAt("");
  act(() =>
    useIntents.getState().openTicket({ symbol: "TCS", side: "SELL", quantity: 7321, price: 99.98 }),
  );
  act(() => useIntents.getState().askInChat("my private question"));
  await waitFor(() => expect(params()["symbol"]).toBe("TCS"));
  await user.type(await screen.findByRole("textbox", { name: "Quantity" }), "5");
  expect(window.location.search).not.toMatch(/7321|99\.98|SELL|private|quantity|price/i);
});

const on = (id: string, title: string, is: boolean) =>
  ({ id, title, on: is, state: is ? "live" : "off" }) as const;

it("opens the screen of an integration that is on from the search box, and keeps it in the address", async () => {
  const { user } = await openAt("", {
    getIntegrations: async () => [
      on("vibe_factors", "Factor lab", true),
      on("openbb", "OpenBB", false),
    ],
  });
  await user.keyboard("{Control>}k{/Control}");
  expect(await screen.findByRole("option", { name: "Open Factor lab" })).toBeVisible();
  expect(screen.queryByRole("option", { name: /Open (World|OpenBB|Global rates)/ })).toBeNull();
  await user.keyboard("open factor lab{Enter}");
  await waitFor(() => expect(params()).toMatchObject({ dock: "integration_vibe_factors" }));
  expect(await screen.findByRole("tab", { name: "Factor lab" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});
