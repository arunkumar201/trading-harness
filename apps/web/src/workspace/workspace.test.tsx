import { act, screen, within, waitFor } from "@testing-library/react";
import { Toaster } from "sonner";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import { useChatStore } from "@/features/chat/store";
import { makeQuote, renderPanel } from "@/test/render";

import { currentLayout } from "./layouts/layout";
import { closePalette } from "./palette-store";
import { useIntents, usePreferences } from "./preferences";
import { Workspace } from "./workspace";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

const wide = (matches: boolean) =>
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

const openTab = () => screen.getByRole("tab", { selected: true });
/** The place at the foot of a phone that is open. */
const openPlace = () =>
  within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", {
    current: "page",
  });

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  closePalette();
});

it("finds a stock from the keyboard", async () => {
  wide(true);
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  await user.keyboard("{Control>}k{/Control}");
  const palette = await screen.findByRole("dialog", { name: "Search or run" });
  await user.keyboard("Tata Consultancy");
  await within(palette).findByRole("option", { name: /^TCS NSE/, selected: true });
  await user.keyboard("{Enter}");
  expect(usePreferences.getState().symbol).toBe("TCS");
  expect(screen.queryByRole("dialog")).toBeNull();
  await user.keyboard("{Control>}k{/Control}reliance");
  const group = await screen.findByRole("group", { name: "Stocks" });
  const stocks = within(group).getAllByRole("option");
  expect(stocks.map((option) => option.textContent)).toEqual([
    "RELIANCE NSEReliance Industries",
    "RELIANCE BSEReliance Industries",
  ]);
  await user.clear(screen.getByRole("combobox"));
  await user.keyboard("bse tcs");
  await screen.findByRole("option", { name: /^TCS BSE/, selected: true });
  await user.keyboard("{Enter}");
  expect(usePreferences.getState().symbol).toBe("BSE:TCS");
}, 15_000);

it("knows the saved layouts before the search opens", async () => {
  wide(true);
  const api = sample();
  usePreferences.setState({ dockTab: "orders" });
  await api.saveLayout(currentLayout("Morning"));
  usePreferences.setState({ dockTab: "positions" });
  const listLayouts = vi.fn(api.listLayouts);
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, { ...api, listLayouts });
  await vi.waitFor(() => expect(listLayouts).toHaveBeenCalled());
  await act(async () => void (await listLayouts.mock.results[0]?.value));
  await user.keyboard("{Control>}k{/Control}Open the layout Morning");
  await screen.findByRole("option", { name: "Open the layout Morning", selected: true });
  await user.keyboard("{Enter}");
  expect(usePreferences.getState().dockTab).toBe("orders");
}, 15_000);

it("shows one panel at a time on a phone and follows a Buy press to the ticket", async () => {
  wide(false);
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  expect(openPlace()).toHaveAccessibleName("Chart");
  await user.keyboard("{Control>}k{/Control}");
  await user.keyboard("Buy RELIANCE{Enter}");
  expect(openPlace()).toHaveAccessibleName("Trade");
  await user.keyboard("{Control>}k{/Control}");
  await user.keyboard("Open News{Enter}");
  expect(openTab()).toHaveAccessibleName("News");
  expect(openPlace()).toHaveAccessibleName("More");
  await user.click(screen.getByRole("button", { name: "Portfolio" }));
  expect(openTab()).toHaveAccessibleName("Positions");
});

it("follows every tap on a phone, also for the stock or backtest that is open", async () => {
  wide(false);
  renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  act(() => useIntents.getState().openTicket({ symbol: "ITC", side: "SELL" }));
  expect(openPlace()).toHaveAccessibleName("Trade");
  act(() => usePreferences.getState().setSymbol("ITC"));
  expect(openPlace()).toHaveAccessibleName("Chart");
  for (let i = 0; i < 2; i++) {
    act(() => useIntents.getState().openBacktest("b1"));
    expect(openTab()).toHaveAccessibleName("Backtests");
    act(() => useIntents.getState().askInChat("Why?"));
    expect(openTab()).toHaveAccessibleName("Chat");
  }
});

it("offers to sign out only where a sign-in is needed", async () => {
  wide(true);
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  await user.keyboard("{Control>}k{/Control}");
  await screen.findByRole("option", { name: "Theme: dark" });
  await user.keyboard("Sign out");
  expect(await screen.findByRole("option", { name: "Ask the assistant: Sign out" })).toBeVisible();
  expect(screen.queryByRole("option", { name: "Sign out" })).toBeNull();
});

it("doesn't look signed out when signing out failed", async () => {
  wide(true);
  const onSignedOut = vi.fn();
  const signOut = vi
    .fn<() => Promise<void>>()
    .mockRejectedValueOnce(new ApiError("unreachable", "The backend isn't answering."))
    .mockResolvedValueOnce();
  const { user } = renderPanel(
    <>
      <Workspace onSignedOut={onSignedOut} />
      <Toaster />
    </>,
    {
      ...sample(),
      getSession: async () => ({ required: true, authenticated: true, role: "admin", name: null }),
      signOut,
    },
  );
  useChatStore.setState({ draft: "", conversationId: "c1" });
  await user.keyboard("{Control>}k{/Control}");
  await screen.findByRole("option", { name: "Sign out" });
  await user.keyboard("Sign out{Enter}");
  expect(await screen.findByText("The backend isn't answering.")).toBeVisible();
  expect(onSignedOut).not.toHaveBeenCalled();
  await user.keyboard("{Control>}k{/Control}Sign out{Enter}");
  await vi.waitFor(() => expect(onSignedOut).toHaveBeenCalledOnce());
  expect(useChatStore.getState().conversationId).toBeNull();
});

it.each([true, false])("stops trading by shortcut with the search open, wide: %s", async (is) => {
  wide(is);
  const api = sample();
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, api);
  await screen.findByText("Active");
  await user.keyboard("{Control>}k{/Control}");
  await screen.findByRole("dialog", { name: "Search or run" });
  await user.keyboard("{Control>}{Shift>}{Backspace}{/Shift}{/Control}");
  expect(await screen.findByRole("dialog", { name: "Trading is stopped. Why?" })).toBeVisible();
  expect((await api.getAccount()).trading_state).toBe("HALTED");
});

it("draws a price change in a small part of the page, not the whole workspace", async () => {
  wide(true);
  const { tick } = renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  await screen.findByRole("row", { name: /HDFCBANK/ });
  await act(async () => {});
  const drawn = new Set<Node>();
  const observer = new MutationObserver((records) => {
    for (const record of records) drawn.add(record.target);
  });
  observer.observe(document.body, { subtree: true, childList: true, characterData: true });
  tick(makeQuote("ITC", 101, { time: Date.now() + 60_000 }));
  for (const record of observer.takeRecords()) drawn.add(record.target);
  observer.disconnect();
  expect(drawn.size).toBeGreaterThan(0);
  expect(drawn.size).toBeLessThan(15);
});

it("opens the first panel when the kept one is not in this version", async () => {
  wide(true);
  localStorage.setItem(
    "harness.preferences",
    JSON.stringify({ state: { dockTab: "gone", leftTab: "gone" }, version: 1 }),
  );
  await usePreferences.persist.rehydrate();
  renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  for (const name of ["Watchlist", "Positions"]) {
    expect(screen.getByRole("tab", { name })).toHaveAttribute("aria-selected", "true");
  }
});

it("shows the market, the account and the AI view when it opens", async () => {
  wide(true);
  renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  const market = await screen.findByRole("region", { name: "Market summary" });
  expect(await within(market).findByText("Universe index")).toBeVisible();
  expect(market).not.toHaveTextContent(/nifty|sensex/i);
  expect(screen.getByRole("region", { name: "Account figures" })).toBeVisible();
  expect(screen.getByRole("region", { name: "Movers" })).toBeVisible();
  expect(screen.getByRole("region", { name: "Trade" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "AI view" })).toHaveAttribute("aria-selected", "true");
});

const tradingState = () => screen.findByRole("status", { name: "Trading state" });

it("shows over the full width that trading is stopped, also on the assistant's page", async () => {
  wide(true);
  const api = sample();
  await api.setKillSwitch(true, "Prices look wrong");
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, api);
  expect(await tradingState()).toHaveTextContent("Trading is stopped");
  await user.click(screen.getByRole("button", { name: "Assistant" }));
  expect(await tradingState()).toHaveTextContent("Prices look wrong");
});

it("fills the ticket from a phrase and sends nothing", async () => {
  wide(true);
  const api = sample();
  const placeOrder = vi.fn(api.placeOrder);
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, { ...api, placeOrder });
  // The phrase can only be read once the symbols are in.
  await screen.findAllByText("Reliance Industries");
  await user.keyboard("{Control>}k{/Control}");
  await user.keyboard("buy TCS 10");
  expect(await screen.findByRole("option", { name: "Fill the ticket: Buy 10 TCS" })).toBeVisible();
  await user.keyboard("{Enter}");
  expect(await screen.findByRole("textbox", { name: "Quantity" })).toHaveValue("10");
  expect(usePreferences.getState().symbol).toBe("TCS");
  expect(placeOrder).not.toHaveBeenCalled();
});

const view = () => new URLSearchParams(location.search).get("view");
const pages = () => within(screen.getByRole("navigation", { name: "Assistant pages" }));

it("moves between the assistant's own pages", async () => {
  wide(true);
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  await user.click(await screen.findByRole("button", { name: "Goals" }));
  await user.click(pages().getByRole("button", { name: "Instructions" }));
  expect(await screen.findByLabelText("Instructions")).toBeVisible();
  // The address is written a moment after the screen changes.
  await waitFor(() => expect(view()).toBe("assistant"));
  await user.click(pages().getByRole("button", { name: "Approvals" }));
  expect(await screen.findByText("Nothing is waiting for you")).toBeVisible();
  await user.click(pages().getByRole("button", { name: "Schedules" }));
  expect(await screen.findByLabelText("What should it look at?")).toBeVisible();
  await user.click(pages().getByRole("button", { name: "Chat" }));
  expect(await screen.findByRole("region", { name: "Assistant" })).toBeVisible();
});

it("gives the window to the goals, from a new one to its first report", async () => {
  wide(true);
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  await user.click(await screen.findByRole("button", { name: "Goals" }));
  await user.type(
    await screen.findByLabelText("What should it look at?"),
    "Alert me when RELIANCE is above 5000",
  );
  await user.click(screen.getByRole("button", { name: "Save goal" }));
  await user.click(await screen.findByRole("button", { name: "Run now" }));
  expect(await screen.findByText(/^No AI model is connected to this sample/)).toBeVisible();
  expect(screen.getByRole("group", { name: "Alert for RELIANCE" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Workspace" }));
  expect(await within(screen.getByRole("main")).findByText("Chart")).toBeVisible();
});
