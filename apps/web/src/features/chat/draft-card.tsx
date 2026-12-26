import { useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { useAccount } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { AccountSnapshot, FillsIn, OrderDraft, OrderType } from "@/api/types";
import { MoneyPair } from "@/components/money-pair";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import {
  formatInrWhole,
  formatMoney,
  formatPercent,
  formatQuantity,
  formatDeadline,
} from "@/lib/format";
import { exchangeOf, isIndian, tickerOf } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
import { orderName, outcomeText, SIDE_WORD, statusWord } from "@/lib/order-words";
import { purseOf, rateOf, rupeesFor, wholeEquity } from "@/lib/purse";
import { cn } from "@/lib/utils";
import { useIntents } from "@/workspace/preferences";

import { confirmDraft, dismissDraft, useDrafts, type DraftState } from "./drafts";

type Ticket = OrderDraft["ticket"];
type Shown = DraftState | { kind: "waiting" };

const TYPE_WORD: Record<OrderType, string> = {
  MARKET: "Market",
  LIMIT: "Limit",
  SL: "Stop-loss, then limit",
  "SL-M": "Stop-loss, then market",
};

/** An order the chat proposes. Only a press on Confirm places it. `synthetic` is about its prices. */
export function DraftCard({ draft, synthetic }: { draft: OrderDraft; synthetic: boolean }) {
  const { id, ticket, expires_at } = draft;
  const api = useApi();
  const queries = useQueryClient();
  const state = useDrafts(({ drafts }) => drafts[id]);
  const askInChat = useIntents((intents) => intents.askInChat);
  const expired = useExpired(expires_at);
  const refusal = useRefusal("trader", "Confirming or dismissing a draft");
  const card = useRef<HTMLDivElement>(null);

  const undecided = !state || state.kind === "failed";
  const shown: Shown =
    undecided && expired
      ? { kind: "expired", unclear: state?.unclear ?? false }
      : (state ?? { kind: "waiting" });
  const sending = shown.kind === "sending";
  const open = sending || shown.kind === "waiting" || shown.kind === "failed";
  const refused = shown.kind === "answered" && shown.order.status === "REJECTED";
  const { text, bad } = describe(shown, expires_at);

  // The pressed button goes away with the answer, and the keyboard must not be left nowhere.
  const wasOpen = useRef(open);
  useEffect(() => {
    if (wasOpen.current && !open && document.activeElement === document.body) {
      card.current?.focus({ preventScroll: true });
    }
    wasOpen.current = open;
  }, [open]);

  return (
    <div
      ref={card}
      role="group"
      aria-label={`Paper order: ${orderName(ticket)}`}
      tabIndex={-1}
      className="my-1 flex flex-col gap-2 rounded-md border bg-card p-2.5 text-card-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {shown.kind !== "dismissed" && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
            <p className="min-w-0 font-semibold break-words">{orderName(ticket)}</p>
            <SampleBadge label="Paper money" />
          </div>
          <Details draft={draft} synthetic={synthetic} atClose={api.kind === "api"} open={open} />
        </>
      )}
      <p role="status" className={cn("break-words", bad && "text-destructive")}>
        {text}
      </p>
      {open && refusal && <p className="text-xs text-muted-foreground">{refusal}</p>}
      {open && !refusal && (
        <div className="flex gap-2">
          {/* aria-disabled keeps the focus here, so the person can confirm again after a failure. */}
          <Button
            size="sm"
            className="min-w-0 shrink aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
            aria-disabled={sending}
            // The second click of a double click doesn't answer anything new.
            onClick={(event) => event.detail < 2 && void confirmDraft({ api, queries }, draft)}
          >
            {/* The order is named on the button: in a short panel the details can be scrolled away. */}
            <span className="truncate">
              {sending ? "Sending" : "Confirm"} {orderName(ticket)}, paper
            </span>
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
            aria-disabled={sending}
            onClick={() => dismissDraft({ api, queries }, id)}
          >
            Dismiss <span className="sr-only">{orderName(ticket)}</span>
          </Button>
        </div>
      )}
      {!refusal && (refused || ["expired", "changed", "gone"].includes(shown.kind)) && (
        <Button
          size="sm"
          variant="outline"
          className="self-start"
          onClick={() => askInChat(question(ticket))}
        >
          Ask again <span className="sr-only">for {orderName(ticket)}</span>
        </Button>
      )}
    </div>
  );
}

const FILLS: Record<FillsIn, string> = {
  CLOSE: "At the next session's close or later",
  DAY: "At the next sample price",
  PRACTICE: "In a practice session, at the next sample price",
};

function Details({
  draft,
  synthetic,
  atClose,
  open,
}: {
  draft: OrderDraft;
  synthetic: boolean;
  atClose: boolean;
  open: boolean;
}) {
  const { ticket, currency } = draft;
  const account = useAccount().data;
  const lines: [string, ReactNode][] = [
    ["Account", "Paper account"],
    ["Side", SIDE_WORD[ticket.side]],
    ["Stock", `${tickerOf(ticket.symbol)}, ${exchangeOf(ticket.symbol)}`],
    [
      "Quantity",
      `${formatQuantity(ticket.quantity)} ${ticket.quantity === 1 ? "share" : "shares"}`,
    ],
    ["Order type", TYPE_WORD[ticket.order_type]],
  ];
  if (ticket.trigger_price !== null) {
    lines.push(["Trigger price", formatMoney(ticket.trigger_price, currency)]);
  }
  lines.push(
    [
      "Price",
      ticket.price === null
        ? "The market price"
        : `${formatMoney(ticket.price, currency)} or better`,
    ],
    [
      "Value, about",
      <MoneyPair
        key="value"
        value={draft.estimated_value}
        currency={currency}
        rate={account && rateOf(account, currency)}
      />,
    ],
    ["Charges, about", formatMoney(draft.estimated_charges, currency)],
    ["Price data", synthetic ? "Sample data, not a real market" : "From the market"],
  );
  // Once it is decided, the account moves on and these would be about another moment.
  if (open) lines.push(...effect(draft, account));
  // The backend never fills at the moment an order is placed. The sample market does.
  if (atClose)
    lines.push(["Fills", FILLS[(isIndian(ticket.symbol) && account?.fills_in) || "CLOSE"]]);
  // Not in the status line below, which a screen reader would read out each second.
  if (open) lines.push(["Time left", <TimeLeft key="time" until={draft.expires_at} />]);
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
      {lines.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-muted-foreground">{name}</dt>
          <dd className="text-right">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const share = (part: number, of: number): string =>
  of > 0 ? formatPercent((part / of) * 100, { signed: false }) : "–";

/** What the order would do to the account. Worked out here to read, and booked nowhere. */
function effect(
  { ticket, currency, estimated_value, estimated_charges }: OrderDraft,
  account: AccountSnapshot | undefined,
): [string, ReactNode][] {
  if (!account || estimated_value === null || estimated_charges === null) {
    return [["Cash after, about", "–"]];
  }
  const { cash, positions } = purseOf(account, currency);
  const { limits } = account;
  const value = toNumber(estimated_value);
  const isBuy = ticket.side === "BUY";
  const cashAfter = toNumber(cash) + (isBuy ? -value : value) - toNumber(estimated_charges);
  const lines: [string, ReactNode][] = [["Cash after, about", formatMoney(cashAfter, currency)]];
  // The limits are in rupees, so without a rate nobody can say what this does to them.
  const rate = rupeesFor(account, currency);
  if (rate === null) return lines;
  lines.push([
    "Order size limit",
    `${share(value * rate, toNumber(limits.max_order_value))} of ${formatInrWhole(limits.max_order_value)}`,
  ]);
  if (isBuy) {
    const held = positions.find(({ symbol }) => symbol === ticket.symbol);
    const after = toNumber(held?.market_value ?? "0") + value;
    lines.push([
      "Of the account after",
      `${share(after * rate, toNumber(wholeEquity(account)))}, limit ${limits.max_position_pct}%`,
    ]);
  }
  return lines;
}

function TimeLeft({ until }: { until: string }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.ceil((Date.parse(until) - now) / 1000));
  return `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
}

const MAY_EXIST = "The order may have gone through. Look under Orders before you ask again.";

function describe(shown: Shown, expiresAt: string): { text: string; bad?: boolean } {
  switch (shown.kind) {
    case "waiting":
      // Also true for a draft that was confirmed somewhere else, which this page can't know.
      return {
        text: `Placed only if you confirm, and only once. Open until ${formatDeadline(expiresAt)}.`,
      };
    case "sending":
      return { text: "Sending the paper order." };
    case "answered": {
      const { order } = shown;
      return {
        text: `${statusWord(order)}. ${outcomeText(order)} Order ${order.id}.`,
        bad: order.status === "REJECTED",
      };
    }
    case "failed":
      return {
        text: shown.unclear
          ? `No clear answer. ${shown.message} You can confirm again: a draft is placed only once.`
          : `Not placed. ${shown.message}`,
        bad: true,
      };
    case "expired":
      return {
        text: `This draft has expired and can't be confirmed any more. ${
          shown.unclear ? MAY_EXIST : "If you confirmed it before, its order is under Orders."
        }`,
      };
    case "changed":
      return {
        text: `This draft changed after it was shown here, so your press placed nothing.${
          shown.unclear ? ` ${MAY_EXIST}` : ""
        }`,
        bad: true,
      };
    case "gone":
      return { text: `This draft is not open any more. ${MAY_EXIST}` };
    case "dismissed":
      return {
        text: `You dismissed this draft. ${shown.unclear ? MAY_EXIST : "Nothing was sent."}`,
      };
  }
}

/** A command where one can say it, because those work with and without a model. */
function question({ symbol, side, quantity, price, trigger_price: trigger }: Ticket): string {
  if (trigger === null) {
    return `/${side.toLowerCase()} ${symbol} ${quantity}${price === null ? "" : ` limit ${price}`}`;
  }
  const limit = price === null ? "" : ` limit ${price}`;
  return `${side === "BUY" ? "Buy" : "Sell"} ${quantity} ${symbol} stop loss trigger ${trigger}${limit}`;
}

/** Turns true at that time. The backend has the last word, since this device's clock may be off. */
function useExpired(at: string): boolean {
  const [expired, setExpired] = useState(() => Date.parse(at) <= Date.now());
  useEffect(() => {
    if (expired) return;
    const timer = setTimeout(() => setExpired(true), Date.parse(at) - Date.now());
    return () => clearTimeout(timer);
  }, [at, expired]);
  return expired;
}
