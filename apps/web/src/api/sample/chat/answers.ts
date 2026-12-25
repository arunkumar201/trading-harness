import { ApiError, type HarnessApi } from "../../client";
import type { AccountSnapshot, BacktestSpec, NewAlert, OrderDraft, ToolResult } from "../../types";
import {
  formatDateTime,
  formatInr,
  formatPercent,
  formatPrice,
  formatQuantity,
  formatSignedInr,
} from "@/lib/format";
import { triggerText } from "@/lib/alert-trigger";
import { recordText } from "@/lib/forecast-words";
import { toInstrumentId } from "@/lib/instrument";
import { orderName } from "@/lib/order-words";
import { SAMPLE_SOURCE } from "../meta";
import { changePct } from "../market/views";
import { HELP, type Command } from "./parse";

export interface ToolAnswer {
  name: string;
  arguments: Record<string, unknown>;
  run: (signal: AbortSignal | undefined) => Promise<{ result: ToolResult; text: string }>;
}

/** Plain words, or a tool to run whose result becomes words. */
export type Answer = { text: string } | { tool: ToolAnswer };

export type ChatBackend = Pick<
  HarnessApi,
  | "getServices"
  | "getOverview"
  | "getBars"
  | "getEvents"
  | "getForecasts"
  | "startBacktest"
  | "getAccount"
  | "cancelOrder"
  | "listInstruments"
> & { draftOrder: (order: OrderDraft["ticket"]) => Promise<OrderDraft> };

const FREE_CHAT = `No AI model is connected to this sample, so I can only answer simple questions and commands. The full app answers more, and with an AI model connected it talks freely.\n\n${HELP}`;

const CHAT_BACKTEST: Omit<BacktestSpec, "strategy"> = {
  symbols: null,
  start: null,
  end: null,
  lookback: 60,
  top_n: 10,
  rebalance_days: 21,
  initial_capital: 1_000_000,
  costs: "zerodha",
  slippage_bps: 5,
};

const result = (
  summary: string,
  data: object,
  as_of: string | null,
  source = SAMPLE_SOURCE,
): ToolResult => ({ summary, data: { ...data }, source, as_of, synthetic: true });

const percent = (fraction: number | null) =>
  formatPercent(fraction === null ? null : fraction * 100);

export async function answer(
  command: Command,
  api: ChatBackend,
  signal: AbortSignal | undefined,
): Promise<Answer> {
  switch (command.kind) {
    case "talk":
      return { text: FREE_CHAT };
    case "help":
      return { text: `You can write:\n\n${HELP}` };
    case "wrong":
      return { text: command.message };
    case "services":
      return { text: await servicesText(api, signal) };
    case "market":
      return { tool: marketTool(api) };
    case "price":
      return { tool: priceTool(api, "get_price_history", command.symbol) };
    case "quote":
      return { tool: priceTool(api, "get_quote", command.symbol) };
    case "forecast":
      return { tool: forecastTool(api, command.symbol) };
    case "backtest":
      return { tool: backtestTool(api, command.strategy) };
    case "portfolio":
      return { tool: portfolioTool(api) };
    case "news":
      return { tool: newsTool(api) };
    case "order":
      return { tool: orderTool(api, command) };
    case "alert":
    case "watchlist":
      return { tool: proposalTool(command) };
    case "cancel":
      return { tool: cancelTool(api, command.id) };
  }
}

async function servicesText(api: ChatBackend, signal: AbortSignal | undefined): Promise<string> {
  const { services } = await api.getServices({ signal });
  return services.map(({ title, detail }) => `- **${title}**: ${detail}`).join("\n");
}

const marketTool = (api: ChatBackend): ToolAnswer => ({
  name: "get_market_overview",
  arguments: {},
  run: async (signal) => {
    const overview = await api.getOverview({ signal });
    const { breadth, movers, sectors, meta } = overview;
    const list = (items: typeof movers.gainers) =>
      items.map((item) => `- ${item.symbol} ${formatPercent(item.change_pct)}`).join("\n") ||
      "- None";
    const best = sectors[0];
    return {
      result: result(
        `${breadth.advances} stocks up, ${breadth.declines} down, ${breadth.unchanged} unchanged.`,
        overview,
        meta.as_of,
      ),
      text: `${best ? `Best sector: ${best.sector}, ${formatPercent(best.change_pct)}.\n\n` : ""}**Up the most**\n\n${list(movers.gainers)}\n\n**Down the most**\n\n${list(movers.losers)}`,
    };
  },
});

const priceTool = (api: ChatBackend, name: string, symbol: string): ToolAnswer => ({
  name,
  arguments: { symbol, timeframe: "1d" },
  run: async (signal) => {
    const { bars, meta } = await api.getBars(symbol, "1d", { signal });
    const today = bars.at(-1);
    const before = bars.at(-2);
    if (!today || !before) return { result: result("No prices.", {}, meta.as_of), text: "" };
    const change = formatPercent(changePct(today.close, before.close));
    return {
      result: result(
        `${symbol} is at ${formatInr(today.close)}, ${change} today.`,
        { symbol, timeframe: "1d", last: today.close, bars: bars.slice(-30) },
        meta.as_of,
      ),
      text: `**${symbol}** is at ${formatInr(today.close)}, ${change} from the last close. Today it opened at ${formatInr(today.open)} and traded from ${formatInr(today.low)} to ${formatInr(today.high)}.`,
    };
  },
});

const forecastTool = (api: ChatBackend, symbol: string): ToolAnswer => ({
  name: "get_stock_forecast",
  arguments: { symbol },
  run: async (signal) => {
    const found = await api.getForecasts(symbol, null, { signal });
    const lines = found.forecasts.map((forecast) => {
      const model = found.models.find(({ id }) => id === forecast.model_id);
      const said = `${symbol} over ${forecast.horizon} sessions: ${formatPercent(forecast.probability * 100, { signed: false })} chance of a gain before costs. Model ${forecast.model_id}, on trial and not proven, made it on ${formatDateTime(forecast.made_at)}.`;
      return `${said} ${model ? recordText(model.track_record) : ""}`;
    });
    // As the backend's tool: the model stands with each forecast.
    const forecasts = found.forecasts.map((forecast) => {
      const model = found.models.find(({ id }) => id === forecast.model_id);
      return {
        ...forecast,
        model: forecast.model_id,
        model_stage: model?.stage ?? "candidate",
        track_record: model ? recordText(model.track_record) : "Its track record is missing.",
      };
    });
    return {
      result: result(
        lines.join(" "),
        { symbol: found.symbol, forecasts, held_back: [], without: found.without, why_none: null },
        found.forecasts[0]?.as_of ?? null,
      ),
      text: `${lines.map((line) => `- ${line}`).join("\n")}\n\nThe chances are random numbers, so they say nothing about real stocks.`,
    };
  },
});

const backtestTool = (api: ChatBackend, strategy: BacktestSpec["strategy"]): ToolAnswer => ({
  name: "run_backtest",
  arguments: { strategy },
  run: async (signal) => {
    const { id, run } = await api.startBacktest({ ...CHAT_BACKTEST, strategy }, { signal });
    if (!run) throw new ApiError("not_done", "The backtest is still running.");
    const { metrics, meta, spec } = run.report;
    return {
      result: result(
        `${strategy} made ${percent(metrics.net_cagr)} a year after costs.`,
        { id, spec, metrics },
        meta.as_of,
      ),
      text: `After costs, **${strategy}** made ${percent(metrics.net_cagr)} a year. Its deepest fall was ${percent(metrics.net_max_drawdown)} and its Sharpe ratio ${formatPrice(metrics.net_sharpe)}. Costs came to ${formatInr(metrics.total_cost_inr)}. The prices are simulated, so this says nothing about real markets.`,
    };
  },
});

const portfolioTool = (api: ChatBackend): ToolAnswer => ({
  name: "get_paper_account",
  arguments: {},
  run: async (signal) => {
    const account = await api.getAccount({ signal });
    return {
      result: result(
        `The paper account is worth ${formatInr(account.equity)}.`,
        account,
        account.as_of,
      ),
      text: portfolioText(account),
    };
  },
});

function portfolioText({ cash, equity, unrealised_pnl, positions }: AccountSnapshot): string {
  const rows = positions.map(
    (position) =>
      `- ${position.symbol}: ${formatQuantity(position.quantity)} shares, ${formatSignedInr(position.unrealised_pnl)}`,
  );
  return `Worth ${formatInr(equity)}, with ${formatInr(cash)} in cash. Open positions stand at ${formatSignedInr(unrealised_pnl)} before charges.\n\n${rows.join("\n") || "No open positions."}`;
}

const newsTool = (api: ChatBackend): ToolAnswer => ({
  name: "get_world_events",
  arguments: { limit: 5 },
  run: async (signal) => {
    const { events, meta } = await api.getEvents(5, { signal });
    return {
      result: result(`${events.length} latest events.`, { events }, meta.as_of, meta.source),
      text: `${events.map((event) => `- ${event.title} (${formatDateTime(event.occurred_at)})`).join("\n")}\n\nThese events are invented.`,
    };
  },
});

/** Drafts the order and places nothing. The person confirms it on the card that shows the draft. */
const orderTool = (
  api: ChatBackend,
  { side, symbol, quantity, limit }: Extract<Command, { kind: "order" }>,
): ToolAnswer => ({
  name: "draft_paper_order",
  arguments: { side, symbol, quantity, ...(limit === null ? {} : { limit }) },
  run: async () => {
    const draft = await api.draftOrder({
      symbol,
      side,
      quantity,
      order_type: limit === null ? "MARKET" : "LIMIT",
      price: limit === null ? null : String(limit),
      trigger_price: null,
    });
    return {
      result: result(`Draft of ${orderName(draft.ticket)}.`, { draft }, null),
      text: "Check the draft above. The order is placed only when you press Confirm.",
    };
  },
});

/** Suggests a change and makes none. The person confirms it on its card. */
const proposalTool = (command: Extract<Command, { kind: "alert" | "watchlist" }>): ToolAnswer => {
  if (command.kind === "watchlist") {
    const { action, symbols } = command;
    return {
      name: "propose_watchlist_change",
      arguments: { action },
      run: async () => ({
        result: result(
          "A suggested change of the watchlist.",
          { proposal: { kind: "watchlist", action, symbols } },
          null,
          "Your request",
        ),
        text: "Nothing is changed until you press the button on the card.",
      }),
    };
  }
  const { symbol, side, level } = command;
  const trigger = { kind: "price_level", side, level } as const;
  const alert: NewAlert = {
    name: `${symbol}, ${triggerText(trigger)}`.slice(0, 80),
    instrument_id: toInstrumentId(symbol),
    trigger,
  };
  return {
    name: "propose_alert",
    arguments: { symbol },
    run: async () => ({
      result: result(
        "A suggested alert.",
        { proposal: { kind: "alert", symbol, alert } },
        null,
        "Your request",
      ),
      text: "Nothing is set yet. The card shows the alert, and only your press there sets it.",
    }),
  };
};

const cancelTool = (api: ChatBackend, id: string): ToolAnswer => ({
  name: "cancel_paper_order",
  arguments: { id },
  run: async () => {
    const order = await api.cancelOrder(id);
    const text = `${orderName(order)} (${order.id}) is cancelled.`;
    return { result: result(text, { order }, order.placed_at), text };
  },
});
