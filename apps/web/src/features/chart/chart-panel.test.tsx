import { act, configure, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi, type QuoteStreamHandlers } from "@/api/client";
import { createHttpApi } from "@/api/http";
import { eventStream, fakeBackend, META } from "@/api/http/fake-backend";
import type { Bar, Timeframe, WorldEvent } from "@/api/types";
import { makeAccount, makeQuote, renderPanel, SAMPLE_META } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { ChartPanel } from "./chart-panel";
import { charts, type FakeChart } from "./fake-chart-library";
import { day, ist, makeBar, makeOrder } from "./fixtures";
import { useChartSettings } from "./settings";

vi.mock("lightweight-charts", () => import("./fake-chart-library"));

const START = day("2026-12-22") - 299 * 86_400;
const BARS: Bar[] = Array.from({ length: 300 }, (_, i) => makeBar(START + i * 86_400, 100 + i));
const indexOf = (date: string) => BARS.findIndex(({ time }) => time === day(date));
const NOON = day("2026-12-22") * 1000 + 6 * 3_600_000;

/** Unix seconds, so many minutes after 10:00 in India. */
const at = (minute: number) => ist("2026-12-22T10:00") + minute * 60;

const barsOf = (symbol: string, timeframe: Timeframe, bars = BARS) =>
  Promise.resolve({ symbol, timeframe, bars, meta: SAMPLE_META });

const backend = (extra: Partial<HarnessApi> = {}): Partial<HarnessApi> => ({
  getBars: (symbol, timeframe) => barsOf(symbol, timeframe),
  getAccount: () => Promise.resolve(makeAccount({ orders: [makeOrder()] })),
  listInstruments: () =>
    Promise.resolve({
      meta: SAMPLE_META,
      instruments: [
        {
          symbol: "TCS",
          name: "Tata Consultancy Services",
          sector: "IT",
          exchange: "NSE",
          isin: null,
        },
      ],
    }),
  ...extra,
});

const onlyDaily: HarnessApi["getBars"] = (symbol, timeframe) =>
  timeframe === "1d"
    ? barsOf(symbol, timeframe)
    : Promise.reject(new ApiError("unsupported_timeframe", "Only daily bars are stored.", 400));

const lastChart = (): FakeChart => {
  const chart = charts.at(-1);
  if (!chart) throw new Error("no chart was made");
  return chart;
};
const seriesOf = (type: string) => [...lastChart().all].filter((item) => item.type === type);
/** Minutes after 10:00 and close of each candle. Charts show IST, which is 330 minutes ahead. */
const candles = () =>
  seriesOf("Candlestick")[0]?.data.map(({ time, close }) => [(time - at(0)) / 60 - 330, close]);
const canvas = () => screen.getByRole("application");
const ready = () => screen.findByTestId("chart-legend");

afterEach(() => configure({ reactStrictMode: false }));

beforeEach(() => {
  charts.length = 0;
  useIntents.setState({ chartTrade: null });
  usePreferences.setState({ symbol: "TCS", timeframe: "1d" });
  useChartSettings.setState(useChartSettings.getInitialState());
});

const story = (id: string, occurred_at: string | null, title = `Story ${id}`): WorldEvent => ({
  id,
  title,
  occurred_at,
  available_at: "2026-12-22T04:00:00Z",
  category: "news",
  severity: "low",
  country: null,
  source: "Wire",
  url: null,
  linked_stocks: 1,
  impacts: [],
});

/** A candle for each of these minutes, closing at 100 plus the minute. */
const minuteBars = (minutes: number[]) =>
  minutes.map((minute) => makeBar(at(minute), 100 + minute));

/** A 1 or 5 minute chart on a backend whose stream the test speaks for. */
async function live(timeframe: Timeframe, getBars: HarnessApi["getBars"]) {
  usePreferences.setState({ timeframe });
  let handlers: QuoteStreamHandlers | undefined;
  const streamQuotes: HarnessApi["streamQuotes"] = (_, next) => {
    handlers = next;
    return () => {};
  };
  renderPanel(<ChartPanel />, backend({ getBars, streamQuotes }));
  await ready();
  await waitFor(() => expect(handlers).toBeDefined());
  const price = (minute: number, last: number) =>
    act(() => {
      handlers?.onState("live");
      const quote = makeQuote("TCS", last, { time: at(minute) * 1000 });
      handlers?.onQuotes({ quotes: [quote], meta: SAMPLE_META });
    });
  const correct = (minute: number, close: number, symbol = "TCS") =>
    act(async () => {
      const bar = makeBar(at(minute), close);
      handlers?.onCorrected?.({ symbol, interval: "1m", bar });
    });
  return { price, correct };
}

describe("ChartPanel", () => {
  it("names the symbol and sums the chart up for a screen reader", async () => {
    renderPanel(<ChartPanel />, backend());
    expect(screen.getByRole("status")).toHaveTextContent("Loading the TCS chart");
    await ready();
    expect(screen.getByRole("heading", { name: "TCS NSE" })).toBeVisible();
    expect(await screen.findByText("Tata Consultancy Services")).toBeVisible();
    expect(screen.getByText("Sample")).toBeVisible();
    expect(canvas()).toHaveAccessibleName("TCS daily chart, last price 399.00");
    expect(seriesOf("Candlestick")[0]?.data).toHaveLength(300);
  });

  it("says which exchange the prices come from", async () => {
    usePreferences.setState({ symbol: "BSE:TCS" });
    renderPanel(<ChartPanel />, backend());
    expect(screen.getByRole("heading", { name: "TCS BSE" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Buy TCS BSE" })).toBeVisible();
    await ready();
    expect(canvas()).toHaveAccessibleName("TCS BSE daily chart, last price 399.00");
  });

  it("opens at a backtest's trade, with its entry and exit marked", async () => {
    const trade = {
      symbol: "TCS",
      quantity: 7,
      entry_day: "2026-04-06",
      entry_price: "138.50",
      exit_day: "2026-05-06",
      exit_price: "170.25",
      charges: "3.00",
      net_profit: "200.00",
    };
    const { user, tick } = renderPanel(<ChartPanel />, backend());
    await ready();
    act(() => useIntents.getState().showTrade(trade));
    const { time } = lastChart();
    expect(time.setVisibleLogicalRange).toHaveBeenCalledTimes(1);
    const { from, to } = time.getVisibleLogicalRange();
    expect([from, to]).toEqual([indexOf("2026-04-06") - 10, indexOf("2026-05-06") + 10]);
    const marks = () => seriesOf("Candlestick")[0]?.markers.map(({ text }) => text);
    expect(seriesOf("Candlestick")[0]?.markers.slice(0, 2)).toEqual([
      expect.objectContaining({ text: "Entry 7", time: day("2026-04-06") }),
      expect.objectContaining({ text: "Exit 7", time: day("2026-05-06") }),
    ]);
    // The person's own paper order keeps its mark.
    await waitFor(() => expect(marks()).toEqual(["Entry 7", "Exit 7", "B 10"]));
    expect(
      screen.getByText(/Backtest trade, not a paper order: 7 TCS, in .* at 138\.50/),
    ).toBeVisible();
    expect(screen.queryByText(/The chart starts after/)).not.toBeInTheDocument();

    // Live prices leave the view alone, and hiding the trade takes its marks away.
    tick(makeQuote("TCS", 412.5, { time: NOON }));
    expect(time.setVisibleLogicalRange).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Hide trade" }));
    expect(marks()).toEqual(["B 10"]);

    act(() => useIntents.getState().showTrade({ ...trade, entry_day: "2020-01-06" }));
    expect(screen.getByText(/The chart starts after this trade began/)).toBeVisible();
    expect(marks()).toEqual(expect.arrayContaining(["Exit 7", "B 10"]));
    const old = { ...trade, entry_day: "2020-01-06", exit_day: "2020-02-10" };
    act(() => useIntents.getState().showTrade(old));
    expect(
      screen.getByText(/This trade ended before the chart starts, so it is not marked\./),
    ).toBeVisible();
    expect(screen.queryByText(/The chart starts after/)).not.toBeInTheDocument();
    expect(marks()).toEqual(["B 10"]);
    // Another stock has none of it.
    act(() => usePreferences.getState().setSymbol("INFY"));
    expect(screen.queryByText(/Backtest trade/)).not.toBeInTheDocument();
  });

  it("puts live prices on the last bar without loading the data again", async () => {
    const { tick } = renderPanel(<ChartPanel />, backend());
    const legend = await ready();
    const candles = seriesOf("Candlestick")[0];
    candles?.setData.mockClear();
    tick(makeQuote("TCS", 412.5, { time: NOON, volume: 123_000, low: 398, high: 413 }));
    expect(candles?.data.at(-1)).toMatchObject({ close: 412.5, high: 413 });
    expect(candles?.setData).not.toHaveBeenCalled();
    expect(legend).toHaveTextContent("C 412.50");
    expect(legend).toHaveTextContent("Vol 1.2 L");
    act(() => canvas().focus());
    expect(canvas()).toHaveAccessibleName(/last price 412\.50/);
  });

  it("starts a new bar the next day and draws the final price of the one before", async () => {
    const { feed, tick } = renderPanel(<ChartPanel />, backend());
    await ready();
    act(() =>
      feed.quotes.push([
        makeQuote("TCS", 405, { time: NOON }),
        makeQuote("TCS", 407, { time: NOON + 86_400_000 }),
      ]),
    );
    tick(makeQuote("TCS", 408, { time: NOON + 86_400_001 }));
    const data = seriesOf("Candlestick")[0]?.data ?? [];
    expect(data.slice(-2).map((point) => point.close)).toEqual([405, 408]);
  });

  it("has every candle once after a break in the prices, with the backend's own values", async () => {
    usePreferences.setState({ timeframe: "5m" });
    const early = [0, 5].map((minute) => makeBar(at(minute), 100));
    const late = [0, 5, 10, 15, 20].map((minute) => makeBar(at(minute), 100 + minute));
    const getBars = vi
      .fn<HarnessApi["getBars"]>()
      .mockImplementationOnce((symbol, timeframe) => barsOf(symbol, timeframe, early))
      .mockImplementation((symbol, timeframe) => barsOf(symbol, timeframe, late));
    let handlers: QuoteStreamHandlers | undefined;
    const streamQuotes: HarnessApi["streamQuotes"] = (_, next) => {
      handlers = next;
      return () => {};
    };
    renderPanel(<ChartPanel />, backend({ getBars, streamQuotes }));
    await ready();
    await waitFor(() => expect(handlers).toBeDefined());
    const price = (minute: number, last: number) =>
      act(() => {
        handlers?.onState("live");
        const quote = makeQuote("TCS", last, { time: at(minute) * 1000 });
        handlers?.onQuotes({ quotes: [quote], meta: SAMPLE_META });
      });
    price(6, 107);
    price(11, 111);
    expect(candles()).toEqual([
      [0, 100],
      [5, 107],
      [10, 111],
    ]);
    act(() => handlers?.onState("offline"));
    price(26, 126);
    await waitFor(() => expect(getBars).toHaveBeenCalledTimes(2));
    await waitFor(() =>
      expect(candles()).toEqual([
        [0, 100],
        [5, 105],
        [10, 110],
        [15, 115],
        [20, 120],
        [25, 126],
      ]),
    );
  });

  it("puts a corrected one-minute candle in place of the old one, or adds it", async () => {
    const getBars = vi.fn<HarnessApi["getBars"]>((symbol, timeframe) =>
      barsOf(symbol, timeframe, minuteBars([0, 1])),
    );
    const { price, correct } = await live("1m", getBars);
    price(3, 103);
    price(4, 104);
    // One from the backend, one built here, and one that was never seen.
    await correct(1, 201);
    await correct(3, 203);
    await correct(2, 202);
    await correct(0, 999, "INFY");
    expect(candles()).toEqual([
      [0, 100],
      [1, 201],
      [2, 202],
      [3, 203],
      [4, 104],
    ]);
    price(4, 105);
    expect(candles()?.at(-1)).toEqual([4, 105]);
    expect(getBars).toHaveBeenCalledTimes(1);
  });

  it("asks for larger bars again after a corrected candle", async () => {
    const getBars = vi
      .fn<HarnessApi["getBars"]>()
      .mockImplementationOnce((symbol, timeframe) =>
        barsOf(symbol, timeframe, [makeBar(at(0), 100), makeBar(at(5), 105)]),
      )
      .mockImplementation((symbol, timeframe) =>
        barsOf(symbol, timeframe, [makeBar(at(0), 200), makeBar(at(5), 105)]),
      );
    const { correct } = await live("5m", getBars);
    await correct(1, 200);
    await waitFor(() =>
      expect(candles()).toEqual([
        [0, 200],
        [5, 105],
      ]),
    );
    expect(getBars).toHaveBeenCalledTimes(2);
  });

  it("has every candle once after a lost event of the real stream", async () => {
    usePreferences.setState({ timeframe: "1m" });
    const getBars = vi
      .fn<HarnessApi["getBars"]>()
      .mockImplementationOnce((symbol, timeframe) => barsOf(symbol, timeframe, minuteBars([0])))
      .mockImplementation((symbol, timeframe) =>
        barsOf(symbol, timeframe, minuteBars([0, 1, 2, 3])),
      );
    const streams = [eventStream(), eventStream()];
    const { fetch, calls } = fakeBackend(() => streams[calls.length - 1]?.response ?? "hang");
    const { streamQuotes } = createHttpApi({ fetch });
    renderPanel(<ChartPanel />, backend({ getBars, streamQuotes }));
    await ready();
    await waitFor(() => expect(calls).toHaveLength(1));
    const send = (stream: number, seq: number, minute: number, last: number) =>
      act(async () => {
        const quote = makeQuote("TCS", last, { time: at(minute) * 1000 });
        streams[stream]?.send("quotes", { seq, quotes: [quote], meta: META });
      });
    await send(0, 1, 1, 101);
    // Number 2, with minute 2, is lost.
    await send(0, 3, 3, 103);
    await waitFor(() => expect(calls).toHaveLength(2), { timeout: 3000 });
    await send(1, 1, 4, 104);
    await waitFor(() =>
      expect(candles()).toEqual([
        [0, 100],
        [1, 101],
        [2, 102],
        [3, 103],
        [4, 104],
      ]),
    );
  });

  it.each(["style", "theme"])("goes on after a change of %s in a hidden tab", async (change) => {
    const { feed } = renderPanel(<ChartPanel />, backend());
    await ready();
    let draw: (() => void) | undefined;
    // A hidden tab: prices come in and no frame is drawn.
    Object.assign(feed.quotes, { requestFrame: (run: () => void) => (draw = run) });
    act(() => feed.quotes.push([makeQuote("TCS", 407, { time: NOON + 86_400_000 })]));
    await act(async () => {
      if (change === "style") useChartSettings.getState().setStyle("line");
      else document.documentElement.classList.toggle("dark");
    });
    expect(() => act(() => draw?.())).not.toThrow();
    expect(await ready()).toHaveTextContent("C 407.00");
  });

  it("shows the bar under the pointer, and the last bar when it leaves", async () => {
    renderPanel(<ChartPanel />, backend());
    const legend = await ready();
    act(() => lastChart().hover(9.2));
    expect(legend).toHaveTextContent("C 109.00");
    expect(legend).toHaveTextContent("SMA 20 –");
    expect(legend).toHaveTextContent("+1.00 (+0.93%)");
    act(() => lastChart().hover());
    expect(legend).toHaveTextContent("C 399.00");
  });

  it("adds and removes indicators and remembers them", async () => {
    const { user } = renderPanel(<ChartPanel />, backend());
    const legend = await ready();
    expect(lastChart().panes()).toHaveLength(2);
    await user.click(screen.getByRole("button", { name: "Indicators" }));
    await user.click(screen.getByRole("menuitemcheckbox", { name: "MACD 12/26/9" }));
    await user.click(screen.getByRole("menuitemcheckbox", { name: "SMA 50" }));
    expect(lastChart().panes()).toHaveLength(3);
    expect(legend).toHaveTextContent("MACD");
    expect(legend).not.toHaveTextContent("SMA 50");
    expect(localStorage.getItem("harness.chart")).toContain('"macd":true');
    expect(charts).toHaveLength(1);
  });

  it("switches between candles and a line on the same chart", async () => {
    const { user } = renderPanel(<ChartPanel />, backend());
    await ready();
    await user.click(screen.getByRole("radio", { name: "Line" }));
    expect(seriesOf("Candlestick")).toHaveLength(0);
    const line = seriesOf("Line").find((item) => item.data.at(-1)?.value === 399);
    expect(line?.markers).toEqual([expect.objectContaining({ text: "B 10" })]);
    expect(charts).toHaveLength(1);
  });

  it("marks paper orders and draws the average and waiting prices", async () => {
    const waiting = makeOrder({ id: "w", status: "OPEN", filled_quantity: 0, price: "380" });
    const account = makeAccount({ orders: [waiting, makeOrder()] });
    renderPanel(<ChartPanel />, backend({ getAccount: () => Promise.resolve(account) }));
    await ready();
    await waitFor(() => expect(seriesOf("Candlestick")[0]?.markers).toHaveLength(1));
    expect(seriesOf("Candlestick")[0]?.lines).toEqual([
      expect.objectContaining({ price: 380, title: "Buy 10 limit" }),
    ]);
  });

  it("marks the news of this stock and shows its titles as text", async () => {
    usePreferences.setState({ symbol: "BSE:TCS" });
    const hostile = `<img src=x onerror="alert(1)"> TCS wins`;
    const getEvents = vi.fn<HarnessApi["getEvents"]>().mockResolvedValue({
      events: [
        story("a", null, hostile),
        story("b", "2026-12-21T19:30:00Z"),
        story("c", "2026-12-18T05:00:00Z"),
      ],
      meta: { source: "x", as_of: null, health: "ok", detail: "" },
    });
    const order = makeOrder({ symbol: "BSE:TCS", placed_at: "2026-12-20T10:00:00+05:30" });
    const getAccount = () => Promise.resolve(makeAccount({ orders: [order] }));
    const { container } = renderPanel(<ChartPanel />, backend({ getEvents, getAccount }));
    const legend = await ready();
    // Oldest first, as the chart library needs them.
    await waitFor(() =>
      expect(seriesOf("Candlestick")[0]?.markers.map(({ text }) => text)).toEqual([
        "News",
        "B 10",
        "News 2",
      ]),
    );
    expect(getEvents).toHaveBeenCalledWith(100, expect.objectContaining({ symbols: ["TCS"] }));
    expect(legend).toHaveTextContent(`News ${hostile}`);
    expect(legend).toHaveTextContent("News Story b");
    expect(container.querySelector("img")).toBeNull();
    act(() => lastChart().hover(3));
    expect(legend).not.toHaveTextContent("News");
  });

  it("fills the order ticket from Buy and Sell", async () => {
    const { user } = renderPanel(<ChartPanel />, backend());
    await user.click(screen.getByRole("button", { name: "Sell TCS" }));
    expect(useIntents.getState().ticket).toMatchObject({ symbol: "TCS", side: "SELL" });
  });

  it("moves, zooms and resets from the keyboard", async () => {
    const { user } = renderPanel(<ChartPanel />, backend());
    await ready();
    const { time } = lastChart();
    time.resetTimeScale.mockClear();
    act(() => canvas().focus());
    await user.keyboard("{ArrowLeft}");
    expect(time.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: -5, to: 95 });
    await user.keyboard("+");
    expect(time.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: 15, to: 95 });
    await user.keyboard("0");
    expect(time.resetTimeScale).toHaveBeenCalledOnce();
    await user.click(screen.getByRole("button", { name: "Reset zoom" }));
    expect(time.resetTimeScale).toHaveBeenCalledTimes(2);
  });

  it("offers a way back when the backend has no such timeframe", async () => {
    const { user } = renderPanel(<ChartPanel />, backend({ getBars: onlyDaily }));
    await ready();
    await user.click(screen.getByRole("radio", { name: "5 minute" }));
    expect(await screen.findByText("Only daily bars are stored.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Back to 1D" }));
    await waitFor(() => expect(screen.queryByText("Only daily bars are stored.")).toBeNull());
    expect(screen.getByRole("radio", { name: "daily" })).toBeChecked();
  });

  it("says what went wrong and tries again", async () => {
    const getBars = vi
      .fn<HarnessApi["getBars"]>()
      .mockRejectedValueOnce(new ApiError("down", "The backend is not answering."))
      .mockImplementation((symbol, timeframe) => barsOf(symbol, timeframe));
    const { user } = renderPanel(<ChartPanel />, backend({ getBars }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The backend is not answering.");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await ready();
  });

  it("says so when there are no bars", async () => {
    renderPanel(<ChartPanel />, backend({ getBars: (s, t) => barsOf(s, t, []) }));
    expect(await screen.findByText("No prices for TCS yet")).toBeVisible();
  });

  it("cleans up in StrictMode and on unmount", async () => {
    configure({ reactStrictMode: true });
    const { unmount } = renderPanel(<ChartPanel />, backend());
    await ready();
    expect(charts).toHaveLength(2);
    expect(charts[0]?.remove).toHaveBeenCalledOnce();
    expect(charts[1]?.remove).not.toHaveBeenCalled();
    unmount();
    expect(charts[1]?.remove).toHaveBeenCalledOnce();
  });
});
