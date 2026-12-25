import { ALERT_INTERVALS, type AlertDraft } from "@/api/http/tool-shapes";
import type { Quote, ServerAlert } from "@/api/types";
import { alertName, isTriggerMet } from "@/lib/alert-trigger";
import { formatInr, formatPercent } from "@/lib/format";
import { toInstrumentId } from "@/lib/instrument";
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
  | "announcement"
  | "news"
  | "daily_loss"
  | "forecast_change"
  | `${"rsi" | "sma" | "ema" | "macd"}_${"above" | "below"}`;

const LOSS = "% of the limit";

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

/** Everything that the backend can check, with the numbers that people usually start from. */
export const SERVER_CHOICES: readonly [Choice, ...Choice[]] = [
  ...PRICE_CHOICES,
  {
    id: "announcement",
    group: "News",
    label: "Company announces something",
    level: null,
    help: "One message for each new announcement to NSE, soon after this app has loaded it.",
  },
  {
    id: "news",
    group: "News",
    label: "News bears on it",
    level: null,
    help: "One message for each new story that names the company or that a rule links to it. A link is no forecast.",
  },
  {
    id: "forecast_change",
    group: "Forecast",
    label: "Forecast turns or moves",
    level: "Points moved",
    help: "A new forecast that turns from rise to fall or back, or whose chance of a gain moved this many points from the same model's one before: from 50% to 60% is 10. NSE listings only.",
  },
  {
    id: "daily_loss",
    group: "Your paper account",
    label: "The account loses in a day",
    level: LOSS,
    help: "One message a day, when the account has lost this much of the daily loss limit.",
  },
  {
    id: "volume_jump",
    group: "Volume",
    label: "Volume jumps",
    level: "Times average",
    intervals: ["5m", "1m", "15m", "1d"],
    help: "A bar's volume beside the average of up to 20 bars before it today. Quiet for the first 5 bars. With daily closing prices only, pick 1 day.",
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

export function startLevel(condition: ServerCondition, quote: Quote | undefined): string {
  if (condition.startsWith("price")) return quote?.last.toFixed(2) ?? "";
  if (condition.startsWith("move")) return "2.00";
  if (condition === "volume_jump") return "3";
  if (condition === "daily_loss") return "80";
  if (condition === "forecast_change") return "10";
  if (condition === "rsi_above") return "70";
  if (condition === "rsi_below") return "30";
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

function readTrigger(condition: ServerCondition, input: AlertInput): Trigger | AlertProblem {
  if (condition === "announcement" || condition === "news") {
    const all = { tags: [], keywords: [], min_severity: 0, verified_only: false };
    return { kind: "event", kinds: [condition], ...all };
  }
  if (condition === "forecast_change") {
    const points = toNumber(input.level);
    if (points === null || points <= 0 || points > 100) {
      return wrong("level", "Enter percentage points above 0, up to 100.");
    }
    return { kind: "forecast_change", points };
  }
  if (condition === "daily_loss") {
    const pct = toNumber(input.level);
    if (pct === null || pct <= 0 || pct > 100) {
      return wrong("level", "Enter a share of the limit above 0, up to 100.");
    }
    return { kind: "daily_loss", pct_of_limit: pct };
  }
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
  const instrument_id = trigger.kind === "daily_loss" ? null : toInstrumentId(symbol);
  const alert = { name: alertName(instrument_id, trigger), instrument_id, trigger };
  // Each announcement, story, changed forecast or day of loss is another one to hear of.
  if (
    trigger.kind === "event" ||
    trigger.kind === "daily_loss" ||
    trigger.kind === "forecast_change"
  ) {
    return { ...alert, repeat: "every" };
  }
  if (trigger.kind === "volume_jump" || trigger.kind === "indicator") {
    // Nobody here knows whether it is true now. So the backend waits for it to become true.
    return { ...alert, fire_if_already_true: false };
  }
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
