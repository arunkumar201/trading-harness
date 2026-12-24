import { ALERT_INTERVALS, type AlertDraft } from "@/api/http/tool-shapes";
import type { Quote, ServerAlert, ServicesData } from "@/api/types";
import { alertName, isTriggerMet } from "@/lib/alert-trigger";
import { formatInr, formatPercent } from "@/lib/format";
import { exchangeOf, labelOf, toInstrumentId } from "@/lib/instrument";
import { selectChangePct } from "@/live/hooks";

import { type AlertChoice, type AlertInput, type AlertProblem, PERCENT, PRICE } from "./alert-form";
import { parseLevel } from "./conditions";

export type ServerCondition =
  | "price_above"
  | "price_below"
  | "move_up"
  | "move_down"
  | "move_any"
  | "volume_jump"
  | `${"rsi" | "sma" | "ema" | "macd"}_${"above" | "below"}`
  | "news_stock"
  | "news_any"
  | "forecast_5"
  | "forecast_20"
  | "daily_loss";

type Choice = AlertChoice<ServerCondition>;
type Trigger = AlertDraft["trigger"];

/** On the price alone. The sample can check these, because it needs no bars for them. */
export const PRICE_CHOICES: readonly [Choice, ...Choice[]] = [
  { id: "price_above", group: "Price", label: "Price at or above", level: PRICE },
  { id: "price_below", group: "Price", label: "Price at or below", level: PRICE },
  { id: "move_up", group: "Day change", label: "Moves up in a day by", level: PERCENT },
  { id: "move_down", group: "Day change", label: "Moves down in a day by", level: PERCENT },
  { id: "move_any", group: "Day change", label: "Moves up or down in a day by", level: PERCENT },
];

const INDICATOR = {
  group: "Indicator",
  // Five minutes is the backend's own choice, so it stands first.
  intervals: ["5m", ...ALERT_INTERVALS.filter((interval) => interval !== "5m")],
  help: "Judged once, when a bar closes, so it never changes its mind inside a bar.",
} as const;
const MACD_HELP = `MACD of 12, 26 and 9 bars. ${INDICATOR.help}`;

const indicator = (id: ServerCondition, label: string, rest: Partial<Choice>): Choice => ({
  ...INDICATOR,
  id,
  label,
  level: null,
  ...rest,
});

/** What the backend checks on live prices, with the numbers that people usually start from. */
const LIVE_CHOICES: readonly [Choice, ...Choice[]] = [
  ...PRICE_CHOICES,
  {
    id: "volume_jump",
    group: "Volume",
    label: "Volume jumps",
    level: "Times average",
    intervals: ["5m", "1m", "15m"],
    help: "A bar's volume beside the average of up to 20 bars before it today. Quiet for the first 5 bars.",
  },
  indicator("rsi_above", "RSI above", { level: "RSI level", period: "14" }),
  indicator("rsi_below", "RSI below", { level: "RSI level", period: "14" }),
  indicator("sma_above", "Closes above its average (SMA)", { period: "20" }),
  indicator("sma_below", "Closes below its average (SMA)", { period: "20" }),
  indicator("ema_above", "Closes above its average (EMA)", { period: "20" }),
  indicator("ema_below", "Closes below its average (EMA)", { period: "20" }),
  indicator("macd_above", "MACD histogram above", { level: "Histogram", help: MACD_HELP }),
  indicator("macd_below", "MACD histogram below", { level: "Histogram", help: MACD_HELP }),
];

/** Why the server has no news to look at, or null when it has. */
function newsMissing(services: ServicesData["services"] | undefined): string | null {
  if (!services) return null;
  const news = services.find(({ tools }) => tools.includes("get_world_events"));
  if (news && news.health !== "not_configured") return null;
  const why =
    news?.detail ?? "World news isn't connected. Whoever runs this server can turn it on.";
  return `News alerts aren't available. ${why}`;
}

/** Everything that the backend can check for this stock. What it can't check now says why. */
export function serverChoices(
  symbol: string,
  services: ServicesData["services"] | undefined,
): readonly [Choice, ...Choice[]] {
  const noNews = newsMissing(services);
  const onlyNse = (what: string): string | null =>
    exchangeOf(symbol) === "NSE"
      ? null
      : `${what} are for NSE listings only. Choose the NSE listing of this company.`;
  const news = { group: "News", level: "Words in the headline", words: true } as const;
  const forecast = {
    group: "Forecast",
    level: "Points",
    help: "Percentage points between two forecasts of one model, up or down: from 50% to 60% is 10. Judged when a new forecast is saved.",
    unavailable: onlyNse("Forecasts"),
  } as const;
  return [
    ...LIVE_CHOICES,
    {
      ...news,
      id: "news_stock",
      label: "News about this stock",
      help: "Put commas between words: any one of them is enough. Leave it empty for all news linked to this stock.",
      unavailable: noNews ?? onlyNse("News alerts on one stock"),
    },
    {
      ...news,
      id: "news_any",
      label: "News about any stock",
      help: "Put commas between words: any one of them is enough.",
      unavailable: noNews,
    },
    { ...forecast, id: "forecast_5", label: "Forecast for 5 sessions moves by" },
    { ...forecast, id: "forecast_20", label: "Forecast for 20 sessions moves by" },
    {
      id: "daily_loss",
      group: "Paper account",
      label: "Today's loss reaches",
      level: "% of loss limit",
      help: `Watches your organisation's whole paper account, not only ${labelOf(symbol)}. The account moves on closing prices, so a loss shows when the day's prices are in.`,
    },
  ];
}

export function startLevel(condition: ServerCondition, quote: Quote | undefined): string {
  if (condition.startsWith("price")) return quote?.last.toFixed(2) ?? "";
  if (condition.startsWith("move")) return "2.00";
  if (condition === "volume_jump") return "3";
  if (condition === "rsi_above") return "70";
  if (condition === "rsi_below") return "30";
  if (condition === "daily_loss") return "80";
  if (condition.startsWith("forecast")) return "10";
  return condition.startsWith("macd") ? "0" : "";
}

const wrong = (field: AlertProblem["field"], message: string): AlertProblem => ({ field, message });

/** Any number, also below zero, or null. */
const toNumber = (text: string): number | null => parseLevel("change_above", text);

function readIndicator(condition: ServerCondition, input: AlertInput): Trigger | AlertProblem {
  const [name, side] = condition.split("_") as ["rsi" | "sma" | "ema" | "macd", "above" | "below"];
  const shared = { kind: "indicator", side, interval: input.interval } as const;
  if (name === "macd") {
    const level = toNumber(input.level);
    if (level === null) return wrong("level", "Enter a number, for example 0 or -1.5.");
    // The backend takes a period and doesn't use it: MACD is always 12, 26 and 9.
    return { ...shared, indicator: "macd_histogram", period: 14, level };
  }
  const period = /^\d{1,3}$/.test(input.period.trim()) ? Number(input.period) : 0;
  if (period < 2 || period > 400) return wrong("period", "Enter a number of bars from 2 to 400.");
  if (name !== "rsi") return { ...shared, indicator: name, period, level: null };
  const level = toNumber(input.level);
  if (level === null || level <= 0 || level >= 100) {
    return wrong("level", "Enter an RSI level between 0 and 100.");
  }
  return { ...shared, indicator: "rsi", period, level };
}

const MAX_WORDS = 20;
const MAX_WORD = 80;

function readNews(condition: "news_stock" | "news_any", text: string): Trigger | AlertProblem {
  const keywords = [...new Set(text.split(",").map((word) => word.trim()))].filter(Boolean);
  if (!keywords.length && condition === "news_any") {
    return wrong("level", "Enter at least one word, for example merger.");
  }
  if (keywords.length > MAX_WORDS || keywords.some((word) => word.length > MAX_WORD)) {
    return wrong(
      "level",
      `Enter up to ${MAX_WORDS} words or phrases of up to ${MAX_WORD} characters.`,
    );
  }
  return { kind: "event", kinds: [], tags: [], keywords, min_severity: 0, verified_only: false };
}

function readTrigger(condition: ServerCondition, input: AlertInput): Trigger | AlertProblem {
  if (condition === "price_above" || condition === "price_below") {
    const level = parseLevel("price_above", input.level);
    if (level === null) return wrong("level", "Enter a price above 0.");
    const side = condition === "price_above" ? "above" : "below";
    return { kind: "price_level", side, level };
  }
  if (condition === "volume_jump") {
    const multiple = toNumber(input.level);
    if (multiple === null || multiple <= 1 || multiple > 1000) {
      return wrong("level", "Enter how many times the average, more than 1 and up to 1000.");
    }
    return { kind: "volume_jump", multiple, interval: input.interval };
  }
  if (condition === "move_up" || condition === "move_down" || condition === "move_any") {
    const pct = toNumber(input.level);
    if (pct === null || pct <= 0 || pct > 100) {
      return wrong("level", "Enter a percentage above 0, up to 100.");
    }
    const direction = ({ move_up: "up", move_down: "down", move_any: "either" } as const)[
      condition
    ];
    return { kind: "percent_move", direction, pct };
  }
  if (condition === "news_stock" || condition === "news_any") {
    return readNews(condition, input.level);
  }
  if (condition === "forecast_5" || condition === "forecast_20") {
    const points = toNumber(input.level);
    if (points === null || points <= 0 || points > 100) {
      return wrong("level", "Enter percentage points above 0, up to 100.");
    }
    const horizon_sessions = condition === "forecast_5" ? 5 : 20;
    return { kind: "forecast_change", points, horizon_sessions };
  }
  if (condition === "daily_loss") {
    const pct_of_limit = toNumber(input.level);
    if (pct_of_limit === null || pct_of_limit <= 0 || pct_of_limit > 100) {
      return wrong("level", "Enter a percentage of the daily loss limit above 0, up to 100.");
    }
    return { kind: "daily_loss", pct_of_limit };
  }
  return readIndicator(condition, input);
}

/** The alert to send, or why it can't be set. */
export function readAlert(
  symbol: string,
  condition: ServerCondition,
  input: AlertInput,
  quote: Quote | undefined,
): AlertDraft | AlertProblem {
  const trigger = readTrigger(condition, input);
  if ("field" in trigger) return trigger;
  const anyStock = condition === "news_any" || condition === "daily_loss";
  const instrument_id = anyStock ? null : toInstrumentId(symbol);
  const alert = { name: alertName(instrument_id, trigger), instrument_id, trigger };
  if (trigger.kind === "volume_jump" || trigger.kind === "indicator") {
    // Nobody here knows whether it is true now. So the backend waits for it to become true.
    return { ...alert, fire_if_already_true: false };
  }
  if (trigger.kind !== "price_level" && trigger.kind !== "percent_move") return alert;
  // The service would fire at once, which nobody means by an alert.
  if (quote && isTriggerMet(trigger, quote)) {
    const now =
      trigger.kind === "price_level"
        ? `the price is ${formatInr(quote.last)}`
        : `the day change is ${formatPercent(selectChangePct(quote))}`;
    return wrong("level", `This is already true: ${now} now. Choose another level.`);
  }
  return alert;
}

/** The name somebody gave an alert, or null when it only repeats the rule. */
export const ownName = ({ name, instrument_id, trigger }: ServerAlert): string | null =>
  name === alertName(instrument_id, trigger) ? null : name;
