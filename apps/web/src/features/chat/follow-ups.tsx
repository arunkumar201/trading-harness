import { useRefusal } from "@/api/roles";
import { Button } from "@/components/ui/button";
import { labelOf, toKey } from "@/lib/instrument";

import type { MessageView, ToolCallView } from "./store";
import { baseName } from "./tool-info";

const MOST = 3;

/** What one could ask next, from what was just looked up. All of these work without an AI model. */
export function nextQuestions(tools: readonly ToolCallView[]): string[] {
  const done = tools.filter(({ state }) => state === "done");
  const names = new Set(done.map(({ name }) => baseName(name)));
  const symbol = done.map((tool) => tool.arguments["symbol"]).find((s) => typeof s === "string");
  const has = (...of: string[]) => of.some((name) => names.has(name));
  // A card that waits for a press comes first. More questions would only push it away.
  if (has("draft_paper_order", "propose_alert", "propose_watchlist_change")) return [];
  if (typeof symbol === "string") {
    const stock = labelOf(toKey(symbol));
    return [
      ...(has("get_live_analysis") ? [] : [`What speaks for and against ${stock}?`]),
      ...(has("get_stock_forecast") ? [] : [`Is there a forecast for ${stock}?`]),
      ...(has("get_stock_news") ? [] : [`Any news on ${stock}?`]),
      ...(has("start_research") ? [] : [`Research ${stock}`]),
      `Add ${stock} to my watchlist`,
    ].slice(0, MOST);
  }
  if (has("run_backtest")) {
    const tested = new Set(done.map((tool) => tool.arguments["strategy"]));
    return [
      ...(tested.has("mean_reversion") ? [] : ["Backtest mean reversion"]),
      ...(tested.has("equal_weight") ? [] : ["Backtest equal weight"]),
      ...(tested.has("momentum") ? [] : ["Backtest momentum"]),
    ];
  }
  if (
    has("get_market_overview", "scan_live_analysis", "get_event_impacts", "get_forecast_rankings")
  ) {
    return [
      ...(has("get_market_overview") ? [] : ["How is the market today?"]),
      ...(has("scan_live_analysis") ? [] : ["Which stocks look strongest now?"]),
      ...(has("get_forecast_rankings") ? [] : ["Which stocks does the model expect to rise?"]),
      ...(has("get_event_impacts") ? [] : ["What is in the news?"]),
      "Which stocks look weakest now?",
    ].slice(0, MOST);
  }
  if (has("get_paper_account")) return ["How is the market today?", "Show my alerts"];
  return [];
}

export function FollowUps({
  message,
  onPick,
}: {
  message: MessageView;
  onPick: (text: string) => void;
}) {
  const refusal = useRefusal("trader", "Asking in the chat");
  if (refusal || message.role !== "assistant" || message.state !== "done") return null;
  const questions = nextQuestions(message.tools);
  if (!questions.length) return null;
  return (
    <ul aria-label="Ask next" className="flex flex-wrap gap-1.5">
      {questions.map((text) => (
        <li key={text}>
          <Button size="xs" variant="outline" onClick={() => onPick(text)}>
            {text}
          </Button>
        </li>
      ))}
    </ul>
  );
}
