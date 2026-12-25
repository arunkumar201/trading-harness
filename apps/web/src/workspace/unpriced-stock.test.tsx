import { configure, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { DailyQuotes } from "@/api/http/daily-quotes";
import { fakeBackend, json } from "@/api/http/fake-backend";
import { Transport } from "@/api/http/transport";
import { createSampleApi } from "@/api/sample";
import type { Listing } from "@/api/types";
import { ErrorState } from "@/components/panel-states";
import { MarketStrip } from "@/features/market/market-strip";
import { NoAccount } from "@/features/trading/account/account-figures";
import { renderPanel } from "@/test/render";

import { closePalette } from "./palette-store";
import { useIntents, usePreferences } from "./preferences";
import { planWatchlist } from "./watchlist-plan";
import { Workspace } from "./workspace";

vi.mock("lightweight-charts", () => import("@/features/chart/fake-chart-library"));
// The panels load as they are first drawn, which takes a while on a busy machine.
configure({ asyncUtilTimeout: 20_000 });

/** Listed, with no stored price. The sample market doesn't have it. */
const NEWCO: Listing = {
  symbol: "NEWCO",
  name: "Newco Industries Limited",
  exchange: "NSE",
  isin: "INE000A01010",
  scrip_code: null,
  status: "listed",
  has_prices: false,
  last_price_date: null,
};
const DEMO = "ZELQORA";
const DIRECTORY = { source: "test", as_of: "2026-12-18", count: 1, synthetic: false };

const lookup = vi.fn<HarnessApi["getListings"]>(async (symbols) => ({
  listings: symbols.includes(NEWCO.symbol) ? [NEWCO] : [],
  invented: symbols.filter((symbol) => symbol === DEMO),
  directory: DIRECTORY,
}));

function backend(methods: Partial<HarnessApi> = {}): Partial<HarnessApi> {
  const sample = createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
  return {
    ...sample,
    getListings: lookup,
    getBars: (symbol, timeframe, call) =>
      symbol === NEWCO.symbol
        ? Promise.reject(new ApiError("no_prices", "NEWCO is listed.", 404))
        : sample.getBars(symbol, timeframe, call),
    ...methods,
  };
}

const { getState: preferences } = usePreferences;
const params = () => new URLSearchParams(window.location.search);
const chart = () => screen.findByRole("region", { name: "Chart" });

function openAt(search: string, methods: Partial<HarnessApi> = {}) {
  window.history.pushState(null, "", `/${search}`);
  return renderPanel(<Workspace onSignedOut={() => {}} />, backend(methods));
}

beforeEach(() => {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );
  usePreferences.setState(usePreferences.getInitialState(), true);
  useIntents.setState(useIntents.getInitialState(), true);
  closePalette();
});

describe("a listed stock without a price", () => {
  it("opens, says so without a retry, and stays after a reload", async () => {
    const first = openAt("?symbol=NEWCO");
    const panel = within(await chart());
    expect(await panel.findByText("Listed on NSE. No price loaded yet")).toBeVisible();
    expect(panel.getAllByText(NEWCO.name).length).toBeGreaterThan(0);
    expect(panel.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(preferences().symbol).toBe("NEWCO");
    expect(params().get("symbol")).toBe("NEWCO");

    first.unmount();
    openAt("?symbol=NEWCO");
    expect(await within(await chart()).findByText(/No price loaded yet/)).toBeVisible();
    expect(preferences().symbol).toBe("NEWCO");
  });

  it("waits for the lookup before it changes the chosen stock", async () => {
    let answer: (() => void) | undefined;
    const held = new Promise<void>((done) => (answer = done));
    const asked = vi.fn<HarnessApi["getListings"]>(async (symbols, call) => {
      await held;
      return lookup(symbols, call);
    });
    usePreferences.setState({ symbol: "TCS" });
    openAt("?symbol=NEWCO", { getListings: asked });
    // The price list is there, without NEWCO, and nothing has moved.
    await waitFor(() => expect(asked).toHaveBeenCalled());
    expect(preferences().symbol).toBe("TCS");
    expect(params().get("symbol")).toBe("NEWCO");
    answer?.();
    await waitFor(() => expect(preferences().symbol).toBe("NEWCO"));
    expect(params().get("symbol")).toBe("NEWCO");
  });

  it("keeps the chosen stock when the lookup fails", async () => {
    usePreferences.setState({ symbol: "NEWCO" });
    openAt("", { getListings: () => Promise.reject(new ApiError("unavailable", "Down", 503)) });
    await chart();
    expect(preferences().symbol).toBe("NEWCO");
  });

  it("keeps a watchlist of unpriced stocks when the lookup fails", async () => {
    usePreferences.setState({ watchlist: ["NEWCO", "BSE:NEWCO"], symbol: "RELIANCE" });
    openAt("", { getListings: () => Promise.reject(new ApiError("unavailable", "Down", 503)) });
    await chart();
    expect(preferences().watchlist).toEqual(["NEWCO", "BSE:NEWCO"]);
  });

  it("shows a dash on the watchlist, never a number", async () => {
    usePreferences.setState({ watchlist: ["NEWCO"], symbol: "NEWCO" });
    openAt("");
    const list = within(await screen.findByRole("list", { name: "Watchlist" }));
    const row = (await list.findByText("NEWCO")).closest("li, tr");
    expect(row).toHaveTextContent("–");
    expect(await list.findByText(NEWCO.name)).toBeInTheDocument();
    expect(row?.textContent).not.toMatch(/\d/);
  });
});

const day = (date: string) => ({ date, open: 1, high: 1, low: 1, close: 1, volume: 1 });

/** The daily quotes of one stock, from a backend whose bars are `synthetic` or not. */
const dailyQuotes = (synthetic: boolean) => {
  const server = fakeBackend(() =>
    json({
      symbol: "NEWCO",
      interval: "1d",
      bars: [day("2026-12-17"), day("2026-12-18")],
      meta: {
        source: "Stored daily bars (test)",
        as_of: "2026-12-18",
        adjusted: false,
        synthetic,
        issues: [],
      },
    }),
  );
  const daily = new DailyQuotes(new Transport("", server.fetch));
  return daily.load(["NEWCO"], new AbortController().signal);
};

const none = () => Promise.reject(new ApiError("no_prices_loaded", "none", 400));

describe("with no daily price stored at all", () => {
  it("the strips say so once, without a button to try again", async () => {
    renderPanel(<MarketStrip />, { getRegime: none, getOverview: none });
    expect(await screen.findByText(/No daily prices loaded yet/)).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
    renderPanel(<NoAccount error={new ApiError("no_prices_loaded", "none", 400)} onRetry={none} />);
    expect(screen.getByText("The paper account needs daily prices first.")).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("made-up companies", () => {
  it("leave every watchlist, and an emptied one gets the real starting list", async () => {
    usePreferences.setState({
      symbol: DEMO,
      watchlist: [DEMO],
      watchlists: [{ name: "Mine", symbols: [DEMO, "TCS"] }],
    });
    openAt(`?symbol=${DEMO}`);
    await waitFor(() => expect(preferences().watchlist).toContain("RELIANCE"));
    expect(preferences().watchlist).not.toContain(DEMO);
    expect(preferences().watchlists).toEqual([{ name: "Mine", symbols: ["TCS"] }]);
    await waitFor(() => expect(params().get("symbol")).toBe("RELIANCE"));
  });

  it("leave the account's list too", () => {
    const plan = planWatchlist({
      mine: ["TCS"],
      saved: null,
      person: "asha",
      theirs: [DEMO],
      symbols: ["TCS", "INFY"],
      starting: ["TCS"],
      invented: [DEMO],
    });
    expect(plan).toEqual({ show: ["TCS"], base: ["TCS"], push: true });
  });
});

describe("with no price stored", () => {
  it("a price screen says so and what to do, without a retry", () => {
    renderPanel(
      <ErrorState error={new ApiError("no_prices_loaded", "none", 400)} onRetry={() => {}} />,
    );
    expect(screen.getByText("No daily prices loaded yet")).toBeVisible();
    expect(screen.getByText("Load past days in the Data panel.")).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("an unpriced stock does not take the watchlist prices down", async () => {
    const server = fakeBackend(() =>
      json({ error: { code: "no_prices", message: "NEWCO is listed." } }, 404),
    );
    const daily = new DailyQuotes(new Transport("", server.fetch));
    const batch = await daily.load(["NEWCO"], new AbortController().signal);
    expect(batch.quotes).toEqual([]);
    expect(batch.meta.synthetic).toBe(false);
  });

  it("a stored real close says where it is from, and a made-up one does not", async () => {
    expect((await dailyQuotes(false)).quotes[0]?.source).toBe("Stored daily bars (test)");
    expect((await dailyQuotes(true)).quotes[0]?.source).toBeUndefined();
  });
});
