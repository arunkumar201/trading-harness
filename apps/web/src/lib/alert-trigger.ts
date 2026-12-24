import type { AlertTrigger, NewAlert, Quote } from "@/api/types";

import { formatInr, formatPercent, formatPrice } from "./format";
import { labelOf, toKey } from "./instrument";

const MAX_NAME = 80;

/** Percent from the close of the day before, or null without one. */
const dayMove = ({ last, prev_close }: Quote): number | null =>
  prev_close ? (last / prev_close - 1) * 100 : null;

/** What an alert watches, for one that isn't about a stock. */
const withoutStock = (trigger: AlertTrigger | NewAlert["trigger"]): string =>
  trigger.kind === "daily_loss" ? "Account" : "Any stock";

export const subjectOf = (instrumentId: string | null, trigger: AlertTrigger): string =>
  instrumentId ? labelOf(instrumentId) : withoutStock(trigger);

/** What an alert is called when nobody gave it a name. */
export const alertName = (
  instrumentId: string | null,
  trigger: AlertTrigger | NewAlert["trigger"],
): string =>
  `${instrumentId ? toKey(instrumentId) : withoutStock(trigger)}, ${triggerText(trigger)}`
    .slice(0, MAX_NAME)
    .trim();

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

const SIDE = { above: "at or above", below: "at or below" } as const;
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
      const name =
        indicator === "macd_histogram" ? "MACD histogram" : `${indicator.toUpperCase()}(${period})`;
      return level === null
        ? `A ${interval} bar closes ${side} its ${name}`
        : `${name} on ${interval} bars is ${side} ${formatPrice(level)}`;
    }
    case "event": {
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
    case "forecast_change": {
      const { points, horizon_sessions: sessions } = trigger;
      const over = sessions === null ? "" : ` over ${sessions} session${sessions === 1 ? "" : "s"}`;
      return `Forecast chance of a rise${over} changes by ${points} points`;
    }
  }
}
