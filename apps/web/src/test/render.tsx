import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, type RenderResult } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NuqsAdapter } from "nuqs/adapters/react";
import type { ReactNode } from "react";

import { ApiError, type HarnessApi } from "@/api/client";
import { ApiContext } from "@/api/context";
import type { AccountSnapshot, DataMeta, Quote, Role, TradingState } from "@/api/types";
import { TooltipProvider } from "@/components/ui/tooltip";
import { LiveFeed } from "@/live/feed";
import { FeedContext } from "@/live/hooks";
import { QuoteStore } from "@/live/quote-store";

export const SAMPLE_META: DataMeta = {
  source: "Test data",
  as_of: "2026-12-22",
  adjusted: true,
  synthetic: true,
  issues: [],
};

export function makeQuote(symbol: string, last: number, extra: Partial<Quote> = {}): Quote {
  return {
    symbol,
    last,
    open: 100,
    high: Math.max(last, 100),
    low: Math.min(last, 100),
    prev_close: 100,
    volume: 1000,
    time: 1,
    ...extra,
  };
}

export function makeAccount(extra: Partial<AccountSnapshot> = {}): AccountSnapshot {
  return {
    cash: "1000000.00",
    equity: "1000000.00",
    starting_cash: "1000000.00",
    realised_pnl: "0.00",
    unrealised_pnl: "0.00",
    charges_paid: "0.00",
    balances: [],
    total: null,
    positions: [],
    orders: [],
    limits: {
      max_order_value: "200000.00",
      max_position_pct: 25,
      max_open_positions: 10,
      max_daily_loss: "30000.00",
      tick_size: "0.01",
    },
    trading_state: "ACTIVE",
    trading_state_reason: null,
    kill_switch: { engaged: false, reason: null },
    synthetic: true,
    as_of: "2026-12-22",
    ...extra,
  };
}

/** Someone signed in with this role. */
export const signedInAs = (role: Role, name = "asha"): Pick<HarnessApi, "getSession"> => ({
  getSession: async () => ({ required: true, authenticated: true, role, name }),
});

/** An admin who also runs the server. */
export const signedInAsOperator = (): Pick<HarnessApi, "getSession"> => ({
  getSession: async () => ({
    required: true,
    authenticated: true,
    role: "admin",
    name: "asha",
    operator: true,
  }),
});

/** The same account after a change of trading state. */
export const makeAccountIn = (state: TradingState, reason: string | null = null): AccountSnapshot =>
  makeAccount({
    trading_state: state,
    trading_state_reason: reason,
    kill_switch: { engaged: state === "HALTED", reason: state === "HALTED" ? reason : null },
  });

/** A backend where every method fails unless the test supplies it. */
export function fakeApi(methods: Partial<HarnessApi> = {}): HarnessApi {
  const base: Partial<HarnessApi> = {
    kind: "sample",
    streamQuotes: () => () => {},
    // Says nothing and never ends, like a run that waits for a worker.
    streamResearch: () => ({
      [Symbol.asyncIterator]: () => ({ next: () => new Promise(() => {}) }),
    }),
    ...methods,
  };
  return new Proxy(base, {
    get(target, name) {
      if (name in target) return Reflect.get(target, name);
      return () => Promise.reject(new ApiError("not_faked", `The test has no ${String(name)}.`));
    },
  }) as HarnessApi;
}

export interface AppRender extends RenderResult {
  user: ReturnType<typeof userEvent.setup>;
  feed: LiveFeed;
  /** Pushes live prices and draws them at once. */
  tick: (...quotes: Quote[]) => void;
}

/** Renders a panel with everything the app puts around it. */
export function renderPanel(ui: ReactNode, methods: Partial<HarnessApi> = {}): AppRender {
  const api = fakeApi(methods);
  const queries = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const quotes = new QuoteStore((run) => run());
  const feed = new LiveFeed(api, quotes);
  const result = render(
    <ApiContext value={api}>
      <QueryClientProvider client={queries}>
        <FeedContext value={feed}>
          <TooltipProvider>
            <NuqsAdapter>{ui}</NuqsAdapter>
          </TooltipProvider>
        </FeedContext>
      </QueryClientProvider>
    </ApiContext>,
  );
  return {
    ...result,
    user: userEvent.setup(),
    feed,
    tick: (...next) => act(() => quotes.push(next)),
  };
}
