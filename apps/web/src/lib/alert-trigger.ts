import type { AlertTrigger, NewAlert, Quote } from "@/api/types";

import { formatInr, formatPercent, formatPrice } from "./format";
import { toKey } from "./instrument";

const MAX_NAME = 80;

/** Percent from the close of the day before, or null without one. */
const dayMove = ({ last, prev_close }: Quote): number | null =>
  prev_close ? (last / prev_close - 1) * 100 : null;

/** What an alert is called when nobody gave it a name. */
export const alertName = (
  instrumentId: string | null,
  trigger: AlertTrigger | NewAlert["trigger"],
): string =>
  `${instrumentId ? toKey(instrumentId) : "Account"}, ${triggerText(trigger)}`.slice(0, MAX_NAME);

/** Whether a price alert is true at this quote, by the rules of packages/monitoring. */
export function isTriggerMet(trigger: NewAlert["trigger"], quote: Quote): boolean {
  if (trigger.kind === "price_level") {
    return trigger.side === "above" ? quote.last >= trigger.level : quote.last <= trigger.level;
  }
  const move = dayMove(quote);
  if (move === null) return false;
  const { direction, pct } = trigger;
  return (direction !== "down" && move >= pct) || (direction !== "up" && -move >= pct);
}

const CROSSING = {
  crossing: "crosses",
  crossing_up: "crosses above",
  crossing_down: "crosses below",
} as const;
const SIDE = { above: "at or above", below: "at or below", ...CROSSING } as const;
const LINE = { above: "closes above", below: "closes below", ...CROSSING } as const;
const LEVEL = { above: "is above", below: "is below", ...CROSSING } as const;
const WAY = { up: "up", down: "down", either: "up or down" } as const;

const span = (seconds: number): string =>
  seconds % 60 === 0 ? `${seconds / 60} min` : `${seconds} s`;

/** Price at or above ₹1,300.00 */
export function triggerText(trigger: AlertTrigger | NewAlert["trigger"]): string {
  switch (trigger.kind) {
    case "price_level":
      return `Price ${SIDE[trigger.side]} ${formatInr(trigger.level)}`;
    case "percent_move": {
      const window = "window_seconds" in trigger ? trigger.window_seconds : null;
      const since = window ? `within ${span(window)}` : "from the previous close";
      const size = formatPercent(trigger.pct, { signed: false });
      return `Moves ${WAY[trigger.direction]} ${size} ${since}`;
    }
    case "volume_jump":
      return `Volume in a ${trigger.interval} bar reaches ${trigger.multiple} times its average`;
    case "indicator": {
      const { indicator, period, side, level, interval } = trigger;
      const label = indicator.replace("_", " ").toUpperCase();
      const name = indicator === "macd_histogram" ? "MACD histogram" : `${label}(${period})`;
      if (trigger.slow_period) {
        const slower = `${label}(${trigger.slow_period})`;
        return `${name} on ${interval} bars ${LEVEL[side]} its ${slower}`;
      }
      return level === null
        ? `A ${interval} bar ${LINE[side]} its ${name}`
        : `${name} on ${interval} bars ${LEVEL[side]} ${formatPrice(level)}`;
    }
    case "event": {
      const { kinds } = trigger;
      const rest = trigger.keywords.length + trigger.tags.length;
      if (!rest && kinds.length === 1 && kinds[0] === "announcement") return "New announcement";
      if (!rest && kinds.length === 1 && kinds[0] === "news") return "News that bears on it";
      const words = [...trigger.keywords, ...trigger.tags, ...trigger.kinds];
      const about = words.length ? ` about ${words.join(", ")}` : "";
      return `${trigger.verified_only ? "Confirmed news" : "News"}${about}`;
    }
    case "stale_feed":
      return `No price for over ${span(trigger.seconds)}`;
    case "daily_loss": {
      const share = formatPercent(trigger.pct_of_limit, { signed: false });
      return `Today's loss reaches ${share} of the daily limit`;
    }
    case "forecast_change":
      return `Forecast turns, or its chance moves by ${trigger.points} points`;
  }
}
