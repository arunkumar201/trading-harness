import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { createSampleApi } from "@/api/sample";
import { useAlerts } from "@/features/alerts/alert-store";
import { useChatStore } from "@/features/chat/store";
import { renderPanel, type AppRender } from "@/test/render";

import { closePalette } from "./palette-store";
import { useIntents, usePreferences } from "./preferences";
import { Workspace } from "./workspace";

vi.mock("lightweight-charts", () => import("@/features/chart/fake-chart-library"));

// The whole workspace on the sample backend, and nothing here touches a pointer.
const SLOW = { timeout: 10_000 };

async function open(): Promise<AppRender> {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );
  const api = createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
  const view = renderPanel(<Workspace onSignedOut={() => {}} />, api);
  await screen.findByRole("form", { name: "Paper order" }, SLOW);
  await screen.findByTestId("chart-legend", {}, SLOW);
  await act(async () => {});
  return view;
}

/** Presses Tab until the control has focus. Fails if it goes all the way round first. */
async function tabTo(user: AppRender["user"], wanted: () => Element): Promise<void> {
  for (let presses = 0; presses < 300; presses++) {
    if (document.activeElement === wanted()) return;
    await user.tab();
  }
  throw new Error(`Tab never reaches ${wanted().outerHTML.slice(0, 200)}`);
}

const region = (name: string) => screen.getByRole("region", { name });
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const tab = (name: string) => screen.getByRole("tab", { name });
const panel = (name: string) => screen.getByRole("tabpanel", { name });

/** Tabs to the open tab of a list, then moves along it with the arrow keys. */
async function openTab(user: AppRender["user"], list: string, name: string): Promise<void> {
  const tabs = () => within(screen.getByRole("tablist", { name: list }));
  await tabTo(user, () => tabs().getByRole("tab", { selected: true }));
  const count = tabs().getAllByRole("tab").length;
  for (let presses = 0; presses < count && document.activeElement !== tab(name); presses++) {
    await user.keyboard("{ArrowRight}");
  }
  expect(tab(name)).toHaveAttribute("aria-selected", "true");
}

const DOCK = "Account and research";

const watchRow = (symbol: string) =>
  within(panel("Watchlist")).getByRole("button", { name: new RegExp(`^${symbol} NSE`) });
const trade = () => within(region("Trade"));
const quantity = () => trade().getByRole("textbox", { name: "Quantity" });
const limitPrice = () => trade().getByRole<HTMLInputElement>("textbox", { name: "Limit price" });
const orders = () => within(panel("Orders"));
const alerts = () => within(panel("Alerts"));
const predictions = () => within(panel("AI view"));
const screenerRows = () => [...panel("Screener").querySelectorAll<HTMLElement>("[data-symbol]")];
/** The table row that holds the focus, counted the way a screen reader counts. */
const focusedRow = () =>
  Number(document.activeElement?.closest("tr")?.getAttribute("aria-rowindex"));

/** jsdom can't scroll. Without this a virtual list never draws a row past the ones it began with. */
function letListsScroll(): void {
  // As tall as any list here, so that the list is not held at its top.
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(10_000);
  HTMLElement.prototype.scrollTo = function (this: HTMLElement, to?: ScrollToOptions | number) {
    const top = typeof to === "object" ? (to.top ?? 0) : 0;
    Object.defineProperty(this, "scrollTop", { configurable: true, value: top });
    fireEvent.scroll(this);
  };
  onTestFinished(() => {
    delete (HTMLElement.prototype as Partial<HTMLElement>).scrollTo;
  });
}

function must<T>(value: T | null | undefined): T {
  if (value === null || value === undefined) throw new Error("Not on the screen");
  return value;
}

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  useIntents.setState({ ticket: null });
  useAlerts.setState(useAlerts.getInitialState(), true);
  useChatStore.setState(useChatStore.getInitialState(), true);
  closePalette();
});

describe("keyboard use", { timeout: 30_000 }, () => {
  it("watchlist: moves between stocks with the arrows and opens one with Enter", async () => {
    const { user } = await open();
    await tabTo(user, () => watchRow("RELIANCE"));
    await user.keyboard("{ArrowDown}");
    const next = must(usePreferences.getState().watchlist[1]);
    expect(watchRow(next)).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(usePreferences.getState().symbol).toBe(next);
  });

  it("chart: reaches the timeframes and the Buy button, which moves to the ticket", async () => {
    const { user } = await open();
    await tabTo(user, () => screen.getByRole("radio", { name: "daily" }));
    await user.keyboard("{ArrowRight}");
    await user.keyboard(" ");
    expect(usePreferences.getState().timeframe).not.toBe("1d");
    await tabTo(user, () => button("Buy RELIANCE"));
    await user.keyboard("{Enter}");
    await waitFor(() => expect(quantity()).toHaveFocus());
  });

  it("ticket, orders and positions: places an order and finds it in both lists", async () => {
    const { user } = await open();
    await tabTo(user, quantity);
    await user.clear(quantity());
    await user.keyboard("3{Enter}");
    expect(button("Buy 3 RELIANCE")).toHaveFocus();
    await user.keyboard("{Enter}");
    await screen.findByText("Filled: Buy 3 RELIANCE", {}, SLOW);

    await openTab(user, DOCK, "Orders");
    expect(await orders().findByRole("row", { name: /RELIANCE.*Filled/ }, SLOW)).toBeVisible();

    await openTab(user, DOCK, "Positions");
    const positions = within(panel("Positions"));
    expect(await positions.findByRole("row", { name: /RELIANCE/ }, SLOW)).toBeVisible();
    // Shares bought today are locked, so sell one the sample account already held.
    await tabTo(user, () => positions.getByRole("button", { name: "Sell HDFCBANK" }));
    await user.keyboard("{Enter}");
    await waitFor(() => expect(quantity()).toHaveFocus());
    expect(trade().getByRole("radio", { name: "Sell" })).toBeChecked();
  });

  it("orders: cancels a waiting order", async () => {
    const { user } = await open();
    await tabTo(user, () => trade().getByRole("radio", { name: "MARKET" }));
    await user.keyboard("{ArrowRight} ");
    await tabTo(user, limitPrice);
    const last = Number(limitPrice().value.replaceAll(",", ""));
    await user.clear(limitPrice());
    // Far enough under the market that it waits.
    await user.keyboard(`${(Math.round(last * 0.9 * 10) / 10).toFixed(2)}{Enter}`);
    expect(button("Buy 1 RELIANCE")).toHaveFocus();
    await user.keyboard("{Enter}");

    await openTab(user, DOCK, "Orders");
    const cancel = () => orders().getByRole("button", { name: /^Cancel/ });
    await waitFor(() => expect(cancel()).toBeEnabled(), SLOW);
    await tabTo(user, cancel);
    await user.keyboard("{Enter}");
    expect(await orders().findByRole("row", { name: /Cancelled/ }, SLOW)).toBeVisible();
  });

  it("screener: walks the results, opens a stock and adds it to the watchlist", async () => {
    // jsdom has no layout, and the virtual list draws only what fits.
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
    // The open stock's row follows the day's sample prices, and can be the last one drawn.
    letListsScroll();
    const { user } = await open();
    await openTab(user, "Markets", "Screener");
    await waitFor(() => expect(screenerRows().length).toBeGreaterThan(1), SLOW);
    await tabTo(user, () => must(screenerRows().find((row) => row.tabIndex === 0)));
    await user.keyboard("{Enter}");
    const first = usePreferences.getState().symbol;
    const start = focusedRow();
    await user.keyboard("{ArrowDown}");
    await waitFor(() => expect(focusedRow()).toBe(start + 1));
    await user.keyboard("{Enter}");
    const second = usePreferences.getState().symbol;
    expect(second).not.toBe(first);
    const watched = usePreferences.getState().watchlist.includes(second);
    await user.tab();
    await user.keyboard("{Enter}");
    expect(usePreferences.getState().watchlist.includes(second)).toBe(!watched);
    // The last stock is far outside what was drawn, so this scrolls on every run.
    await user.keyboard("{Shift>}{Tab}{/Shift}{End}");
    const table = must(document.activeElement?.closest("table"));
    await waitFor(() => expect(focusedRow()).toBe(Number(table.getAttribute("aria-rowcount"))));
  });

  it("alerts: adds an alert and deletes it", async () => {
    const { user } = await open();
    await openTab(user, DOCK, "Alerts");
    const level = () => alerts().getByRole("textbox", { name: "Price, ₹" });
    await waitFor(() => expect(level()).not.toHaveValue(""), SLOW);
    await tabTo(user, level);
    await user.clear(level());
    await user.keyboard("999999{Enter}");
    const added = await alerts().findByRole("list", { name: "Alerts" });
    await tabTo(user, () => within(added).getByRole("button", { name: /Delete|Remove/ }));
    await user.keyboard("{Enter}");
    expect(alerts().queryByRole("list", { name: "Alerts" })).toBeNull();
  });

  it("predictions: turns the experimental ranking off and on, and opens a stock from it", async () => {
    const { user } = await open();
    await openTab(user, "AI", "AI view");
    // The two views are one group of radio buttons, so an arrow key goes on to the other.
    await tabTo(user, () => predictions().getByRole("radio", { name: "This stock" }));
    await user.keyboard("{ArrowRight}{Enter}");
    const toggle = await predictions().findByRole("switch", {}, SLOW);
    // Sample prices only have models on trial, so there it is on until someone turns it off.
    await waitFor(() => expect(toggle).toBeChecked(), SLOW);
    await tabTo(user, () => toggle);
    await user.keyboard(" ");
    expect(await predictions().findByText(/^No stock is ranked/, {}, SLOW)).toBeVisible();
    expect(toggle).toHaveFocus();
    await user.keyboard(" ");
    const [table] = await predictions().findAllByRole("table", {}, SLOW);
    const ranked = within(must(table)).getAllByRole("button");
    const target = must(ranked.find((item) => item.title !== usePreferences.getState().symbol));
    await tabTo(user, () => target);
    await user.keyboard("{Enter}");
    expect(usePreferences.getState().symbol).toBe(target.title);
  });

  it("backtests: runs one", async () => {
    const { user } = await open();
    await openTab(user, DOCK, "Backtests");
    const run = await within(panel("Backtests")).findByRole(
      "button",
      { name: "Run backtest" },
      SLOW,
    );
    await tabTo(user, () => run);
    await user.keyboard("{Enter}");
    expect(await screen.findByText("Largest fall", {}, { timeout: 20_000 })).toBeVisible();
  });

  it("news and chat: asks about an event, then sends a command", async () => {
    const { user } = await open();
    await openTab(user, DOCK, "News");
    const ask = await within(panel("News")).findAllByRole("button", { name: "Ask in chat" }, SLOW);
    await tabTo(user, () => must(ask[0]));
    await user.keyboard("{Enter}");
    const message = () => within(panel("Chat")).getByRole("textbox", { name: "Message" });
    await waitFor(() => expect(message()).toHaveFocus());
    expect(message()).not.toHaveValue("");
    await user.clear(message());
    await user.keyboard("/price TCS{Escape}{Enter}");
    // The price is in the answer only, so this is not just the typed command shown back.
    const log = await within(panel("Chat")).findByRole("log");
    await waitFor(() => expect(log).toHaveTextContent(/₹[\d,]+\.\d\d/), SLOW);
  });

  it("layout: reaches every resize handle with Tab", async () => {
    const { user } = await open();
    for (const name of [
      "the left column",
      "Watchlist and screener",
      "Chart",
      "the right column",
      "Order ticket",
    ]) {
      await tabTo(user, () => screen.getByRole("separator", { name: `Resize ${name}` }));
    }
  });
});

it("gives the search box the keyboard each time it opens, and starts it empty", async () => {
  // As in a browser: the closed box stays on the page while it fades out.
  const styles = window.getComputedStyle.bind(window);
  vi.spyOn(window, "getComputedStyle").mockImplementation((element, pseudo) => {
    const found = styles(element, pseudo);
    const state = element.getAttribute("data-state");
    return element.getAttribute("role") === "dialog"
      ? new Proxy(found, {
          get: (target, name) =>
            name === "animationName" ? state : (Reflect.get(target, name, target) as unknown),
        })
      : found;
  });
  const { user } = await open();
  await user.keyboard("{Control>}k{/Control}");
  await waitFor(() => expect(document.activeElement).toHaveAttribute("data-slot", "command-input"));
  await user.keyboard("tcs{Escape}{Control>}k{/Control}");
  await waitFor(() => expect(document.activeElement).toHaveAttribute("data-slot", "command-input"));
  expect(document.activeElement).toHaveValue("");
});
