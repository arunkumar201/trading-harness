import type { NewAlert, Quote, ServerAlert } from "@/api/types";
import { isTriggerMet, triggerText } from "@/lib/alert-trigger";
import { formatInr, formatPercent } from "@/lib/format";
import { tickerOf, toInstrumentId } from "@/lib/instrument";
import { selectChangePct } from "@/live/hooks";

import type { AlertChoice } from "./alert-form";
import { parseLevel } from "./conditions";

export type ServerCondition = "price_above" | "price_below" | "move_up" | "move_down" | "move_any";

export const SERVER_CHOICES = [
  { id: "price_above", label: "Price at or above", isPrice: true },
  { id: "price_below", label: "Price at or below", isPrice: true },
  { id: "move_up", label: "Moves up in a day by", isPrice: false },
  { id: "move_down", label: "Moves down in a day by", isPrice: false },
  { id: "move_any", label: "Moves up or down in a day by", isPrice: false },
] as const satisfies readonly AlertChoice<ServerCondition>[];

const MAX_NAME = 80;
const START_PCT = "2.00";

export const startLevel = (condition: ServerCondition, quote: Quote | undefined): string =>
  condition.startsWith("price") ? (quote?.last.toFixed(2) ?? "") : START_PCT;

function readTrigger(condition: ServerCondition, text: string): NewAlert["trigger"] | string {
  if (condition === "price_above" || condition === "price_below") {
    const level = parseLevel("price_above", text);
    if (level === null) return "Enter a price above 0.";
    const side = condition === "price_above" ? "above" : "below";
    return { kind: "price_level", side, level };
  }
  const pct = parseLevel("change_above", text);
  if (pct === null || pct <= 0 || pct > 100) return "Enter a percentage above 0, up to 100.";
  const direction = ({ move_up: "up", move_down: "down", move_any: "either" } as const)[condition];
  return { kind: "percent_move", direction, pct };
}

/** The alert to send, or why it can't be set. */
export function readAlert(
  symbol: string,
  condition: ServerCondition,
  text: string,
  quote: Quote | undefined,
): NewAlert | string {
  const trigger = readTrigger(condition, text);
  if (typeof trigger === "string") return trigger;
  // The service would fire at once, which nobody means by an alert.
  if (quote && isTriggerMet(trigger, quote)) {
    const now =
      trigger.kind === "price_level"
        ? `the price is ${formatInr(quote.last)}`
        : `the day change is ${formatPercent(selectChangePct(quote))}`;
    return `This is already true: ${now} now. Choose another level.`;
  }
  const instrument_id = toInstrumentId(symbol);
  return { name: nameOf(instrument_id, trigger), instrument_id, trigger };
}

const nameOf = (instrumentId: string, trigger: ServerAlert["trigger"] | NewAlert["trigger"]) =>
  `${tickerOf(instrumentId)}: ${triggerText(trigger)}`.slice(0, MAX_NAME);

/** The name somebody gave an alert, or null when it only repeats the rule. */
export const ownName = ({ name, instrument_id, trigger }: ServerAlert): string | null =>
  instrument_id && name === nameOf(instrument_id, trigger) ? null : name;
