import { act, screen, within } from "@testing-library/react";
import { Toaster } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { makeQuote, renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { useAlerts } from "./alert-store";
import { AlertWatcher } from "./alert-watcher";
import { BrowserAlerts } from "./browser-alerts";

beforeEach(() => {
  usePreferences.setState({ symbol: "TCS" });
  useAlerts.setState({ alerts: [], notify: false });
});

const App = () => (
  <>
    <AlertWatcher />
    <BrowserAlerts />
    <Toaster />
  </>
);

function setup() {
  const view = renderPanel(<App />);
  view.tick(makeQuote("TCS", 100));
  return view;
}

/** The row in the panel. A toast is a list item as well. */
const alertRow = () => within(screen.getByRole("list", { name: "Alerts" })).getByRole("listitem");

/** Not shown in jsdom, so this records what would be. */
function fakeNotifications(permission: NotificationPermission, answer = permission) {
  const shown = vi.fn();
  class FakeNotification {
    static permission = permission;
    static requestPermission = vi.fn(async () => {
      FakeNotification.permission = answer;
      return answer;
    });
    constructor(title: string) {
      shown(title);
    }
    addEventListener() {}
  }
  vi.stubGlobal("Notification", FakeNotification);
  return { shown, ask: FakeNotification.requestPermission };
}

describe("setting an alert", () => {
  it("starts from the symbol and price now, fires once and can be set again", async () => {
    const { user, tick } = setup();
    expect(screen.getByRole("textbox", { name: "Price, ₹" })).toHaveValue("100.00");
    await user.click(screen.getByRole("button", { name: "Add alert" }));
    const row = alertRow();
    expect(row).toHaveTextContent("TCS Price goes above ₹100.00Waiting");

    tick(makeQuote("INFY", 500), makeQuote("TCS", 100, { time: 2 }));
    expect(row).toHaveTextContent("Waiting");
    tick(makeQuote("TCS", 101, { time: 3 }));
    expect(row).toHaveTextContent(/Triggered .* at ₹101\.00/);
    expect(await screen.findByText("TCS went above ₹100.00")).toBeInTheDocument();
    tick(makeQuote("TCS", 102, { time: 4 }));
    expect(row).toHaveTextContent("at ₹101.00");

    await user.click(screen.getByRole("button", { name: /^Set again/ }));
    expect(screen.getByRole("alert")).toHaveTextContent("This is already true");
    tick(makeQuote("TCS", 99, { time: 5 }));
    await user.click(screen.getByRole("button", { name: /^Set again/ }));
    expect(row).toHaveTextContent("Waiting");

    await user.click(screen.getByRole("button", { name: /^Delete/ }));
    expect(screen.getByText("No alerts yet")).toBeVisible();
  });

  it("refuses one that is already true", async () => {
    const { user } = setup();
    const level = screen.getByRole("textbox", { name: "Price, ₹" });
    await user.clear(level);
    await user.type(level, "90{Enter}");
    expect(level).toHaveAccessibleDescription(/already true: the price is ₹100\.00/);
    expect(useAlerts.getState().alerts).toHaveLength(0);
  });

  it("takes a day change", async () => {
    const { user } = setup();
    await user.click(screen.getByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Day change goes below" }));
    const level = screen.getByRole("textbox", { name: "Change, %" });
    expect(level).toHaveValue("0.00");
    await user.clear(level);
    await user.type(level, "-2{Enter}");
    expect(alertRow()).toHaveTextContent("Day change goes below -2.00%");
  });
});

describe("the form", () => {
  it("keeps what is typed, and the focus, when the first price comes", async () => {
    const { user, tick } = renderPanel(<App />);
    const level = screen.getByRole("textbox", { name: "Price, ₹" });
    await user.type(level, "12");
    tick(makeQuote("TCS", 100));
    expect(level).toHaveFocus();
    expect(level).toHaveValue("12");
  });

  it("fills in the first price when nothing is typed", () => {
    const { tick } = renderPanel(<App />);
    tick(makeQuote("TCS", 100));
    expect(screen.getByRole("textbox", { name: "Price, ₹" })).toHaveValue("100.00");
  });

  it("works on a page opened over plain http, which has no crypto.randomUUID", async () => {
    vi.stubGlobal("crypto", { getRandomValues: crypto.getRandomValues.bind(crypto) });
    try {
      const { user } = setup();
      await user.click(screen.getByRole("button", { name: "Add alert" }));
      expect(alertRow()).toHaveTextContent("Waiting");
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("watching", () => {
  const waiting = { id: "a", symbol: "ITC", condition: "price_above", level: 100 } as const;

  it("keeps the symbols of waiting alerts on the stream", async () => {
    vi.useFakeTimers();
    try {
      useAlerts.setState({ alerts: [{ ...waiting, triggered: null }] });
      const streamQuotes = vi.fn(() => () => {});
      renderPanel(<AlertWatcher />, { streamQuotes });
      act(() => void vi.advanceTimersByTime(100));
      expect(streamQuotes).toHaveBeenCalledWith(["ITC"], expect.anything());
    } finally {
      vi.useRealTimers();
    }
  });

  it("sends a browser notification only when that was turned on", async () => {
    const { shown, ask } = fakeNotifications("default", "granted");
    const { user, tick } = setup();
    act(() => useAlerts.setState({ alerts: [{ ...waiting, triggered: null }] }));
    tick(makeQuote("ITC", 101));
    expect(shown).not.toHaveBeenCalled();
    expect(ask).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Turn on browser notifications" }));
    expect(ask).toHaveBeenCalledOnce();
    act(() => useAlerts.setState({ alerts: [{ ...waiting, id: "b", triggered: null }] }));
    tick(makeQuote("ITC", 102, { time: 2 }));
    expect(shown).toHaveBeenCalledExactlyOnceWith("ITC went above ₹100.00");
    vi.unstubAllGlobals();
  });

  it("explains a refused permission", async () => {
    fakeNotifications("default", "denied");
    const { user } = setup();
    await user.click(screen.getByRole("button", { name: "Turn on browser notifications" }));
    expect(screen.getByText(/browser blocks notifications/)).toBeVisible();
    expect(useAlerts.getState().notify).toBe(false);
  });
});

it("offers no alert on a US share, which has no live price", () => {
  usePreferences.setState({ symbol: "NYSE:HARBYLUX" });
  renderPanel(<App />);
  expect(screen.getByText(/^There are no alerts on HARBYLUX NYSE,/)).toBeVisible();
  expect(screen.queryByRole("form", { name: "New alert" })).toBeNull();
});
