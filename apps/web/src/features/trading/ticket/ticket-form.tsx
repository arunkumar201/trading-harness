import { useCallback, useEffect, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import {
  ORDER_TYPES,
  type AccountSnapshot,
  type OrderTicket,
  type Quote,
  type Side,
} from "@/api/types";
import { Button } from "@/components/ui/button";
import { currencySign } from "@/lib/format";
import { currencyOf, exchangeOf, isIndian } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
import { tickSize } from "@/lib/tick";
import { cn } from "@/lib/utils";
import { selectLast, useFeed, useQuoteValue } from "@/live/hooks";

import {
  draftFrom,
  needsPrice,
  needsTrigger,
  parsePrice,
  parseQuantity,
  typeHelp,
  toOrder,
  toTickText,
  withType,
  type Draft,
  type TicketSeed,
} from "./draft";
import { NumberField, SegmentedControl } from "./fields";
import { maxBuyQuantity, referencePrice, validate, type FieldErrors } from "./order-rules";
import { ReviewStep } from "./review-step";
import type { Placement } from "./use-placement";
import { ValueLines } from "./value-lines";

const SIDES = [
  { value: "BUY", label: "Buy", tone: "up" },
  { value: "SELL", label: "Sell", tone: "down" },
] as const satisfies readonly { value: Side; label: string; tone: "up" | "down" }[];
const ONLY_SELL = SIDES.map((side) => ({ ...side, disabled: side.value === "BUY" }));
const TYPES = ORDER_TYPES.map((value) => ({ value, label: value }));
const PICKS = [25, 50, 100] as const;

interface Props {
  symbol: string;
  /** Set when another panel asked for this order. */
  seed: TicketSeed | null;
  account: AccountSnapshot;
  placement: Placement;
  /** This person's role may not place orders. The panel says so. */
  refused: boolean;
}

export function TicketForm({ symbol, seed, account, placement, refused }: Props) {
  const { quotes } = useFeed();
  const { kind } = useApi();
  const exchange = exchangeOf(symbol);
  const least = toNumber(account.limits.tick_size);
  const [draft, setDraft] = useState(() => {
    const first = draftFrom(seed, exchange, least);
    // An empty form starts with what can be done. A side that someone asked for is never swapped.
    return !seed && account.trading_state === "REDUCING"
      ? { ...first, side: "SELL" as Side }
      : first;
  });
  // Changes only when the price moves into another band, so ticks don't redraw the form.
  const selectStep = useCallback(
    (quote: Quote | undefined) => tickSize(quote?.last, exchange, least),
    [exchange, least],
  );
  const step = useQuoteValue(symbol, selectStep);
  const [errors, setErrors] = useState<FieldErrors | null>(null);
  const [reviewing, setReviewing] = useState<OrderTicket | null>(null);
  const [focusRequest, setFocusRequest] = useState(seed ? 1 : 0);
  const form = useRef<HTMLFormElement>(null);
  const quantity = useRef<HTMLInputElement>(null);
  const blocked = account.trading_state === "HALTED" || refused;
  const onlySells = account.trading_state === "REDUCING";

  const buyIsOff = onlySells && draft.side === "BUY";
  const offId = useId();

  useEffect(() => {
    if (focusRequest) quantity.current?.focus();
  }, [focusRequest]);

  // The price is read when it is needed. Subscribing here would redraw the form on every tick.
  const priceOf = (name: string) => selectLast(quotes.get(name));
  const readLast = () => priceOf(symbol);

  const change = (next: Draft) => {
    setDraft(next);
    // Messages first show on review. From then on they follow the typing.
    if (errors) setErrors(validate(symbol, next, account, readLast(), priceOf));
  };

  const review = () => {
    if (buyIsOff) return;
    const problems = validate(symbol, draft, account, readLast(), priceOf);
    setErrors(problems);
    if (Object.keys(problems).length) {
      // After the messages are drawn, so the first marked field is the right one.
      requestAnimationFrame(() =>
        form.current?.querySelector<HTMLInputElement>("[aria-invalid=true]")?.focus(),
      );
      return;
    }
    setErrors(null);
    setReviewing(placement.prepare(toOrder(symbol, draft)));
  };

  const backToForm = () => {
    setReviewing(null);
    setFocusRequest((count) => count + 1);
  };

  const pick = (percent: number) => {
    const order = toOrder(symbol, draft);
    const price = referencePrice(order, readLast());
    const position = account.positions.find((item) => item.symbol === symbol);
    const most =
      draft.side === "SELL"
        ? (position?.sellable_quantity ?? 0)
        : price
          ? maxBuyQuantity(account, symbol, price, priceOf)
          : 0;
    if (most > 0) {
      change({ ...draft, quantity: String(Math.max(1, Math.floor((most * percent) / 100))) });
      return;
    }
    const problem =
      draft.side === "SELL"
        ? validate(symbol, { ...draft, quantity: "1" }, account, null).quantity
        : price
          ? "Your cash and limits don't allow one share at this price."
          : "There is no price yet to work this out from.";
    setErrors({ ...errors, ...(problem ? { quantity: problem } : {}) });
  };

  const stepPrice = (field: "price" | "trigger", direction: 1 | -1) => {
    const current = parsePrice(draft[field]);
    const next = current === null ? readLast() : current + direction * step;
    change({ ...draft, [field]: toTickText(Math.max(step, next ?? step), exchange, least) });
  };

  if (reviewing) {
    return (
      <ReviewStep
        ticket={reviewing}
        account={account}
        isPending={placement.isPending}
        blocked={blocked || (onlySells && reviewing.side === "BUY")}
        onBack={backToForm}
        onPlace={() => {
          void placement.send(reviewing).then((answered) => answered && backToForm());
        }}
      />
    );
  }

  return (
    <form
      ref={form}
      noValidate
      aria-label="Paper order"
      className="flex min-h-0 flex-1 flex-col"
      onSubmit={(event) => {
        event.preventDefault();
        review();
      }}
    >
      <div
        role="region"
        aria-label="Order form"
        // With every field off nothing in here takes focus, and the keyboard must still scroll it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={blocked ? 0 : undefined}
        className="min-h-0 overflow-y-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        <fieldset disabled={blocked}>
          <div className="flex flex-col gap-2 px-3 py-2">
            <SegmentedControl
              legend="Side"
              // The first choice of an order, so the biggest target.
              className="[&_label]:h-10 [&_label]:text-sm"
              value={draft.side}
              options={onlySells ? ONLY_SELL : SIDES}
              onChange={(side) => change({ ...draft, side })}
            />
            <div className="flex flex-col gap-1.5">
              <SegmentedControl
                legend="Order type"
                value={draft.type}
                options={TYPES}
                className="text-xs"
                onChange={(type) => change(withType(draft, type, readLast(), exchange, least))}
              />
              <p className="text-2xs text-muted-foreground">
                {/* The US has no trades during the day here, whatever the hour in India. */}
                {typeHelp(draft.type, kind, isIndian(symbol) ? account.fills_in : "CLOSE")}
              </p>
            </div>
            <NumberField
              label="Quantity"
              unit="shares"
              inputMode="numeric"
              inputRef={quantity}
              value={draft.quantity}
              error={errors?.quantity}
              onChange={(text) => change({ ...draft, quantity: text })}
              onStep={(direction) => {
                const next = (parseQuantity(draft.quantity) ?? 0) + direction;
                change({ ...draft, quantity: String(Math.max(1, next)) });
              }}
            >
              <div className="flex gap-1.5">
                {PICKS.map((percent) => (
                  <Button
                    key={percent}
                    type="button"
                    variant="outline"
                    size="xs"
                    className="h-7 min-w-0 flex-1 px-0 tabular-nums shadow-none"
                    aria-label={`${percent}% of what you can ${draft.side === "BUY" ? "buy" : "sell"}`}
                    onClick={() => pick(percent)}
                  >
                    {percent}%
                  </Button>
                ))}
              </div>
            </NumberField>
            {needsTrigger(draft.type) && (
              <NumberField
                label="Trigger price"
                unit={`${currencySign(currencyOf(symbol))}, steps of ${step.toFixed(2)}`}
                inputMode="decimal"
                value={draft.trigger}
                error={errors?.trigger}
                onChange={(trigger) => change({ ...draft, trigger })}
                onStep={(direction) => stepPrice("trigger", direction)}
              />
            )}
            {needsPrice(draft.type) && (
              <NumberField
                label="Limit price"
                unit={`${currencySign(currencyOf(symbol))}, steps of ${step.toFixed(2)}`}
                inputMode="decimal"
                value={draft.price}
                error={errors?.price}
                onChange={(price) => change({ ...draft, price })}
                onStep={(direction) => stepPrice("price", direction)}
              />
            )}
          </div>
        </fieldset>
      </div>
      <div className="flex shrink-0 flex-col gap-2 border-t px-3 py-2.5">
        <ValueLines order={toOrder(symbol, draft)} account={account} />
        {buyIsOff && !blocked && (
          <p id={offId} className="text-xs text-destructive">
            Only sells are allowed now. Choose Sell to go on.
          </p>
        )}
        <Button
          type="submit"
          size="sm"
          // In the side's colour, as the button that places it is, so a sell can't pass for a buy.
          className={cn(
            "h-10 font-semibold text-white dark:text-neutral-950",
            draft.side === "BUY" ? "bg-up hover:bg-up/90" : "bg-down hover:bg-down/90",
          )}
          disabled={blocked || buyIsOff || placement.isPending}
          aria-describedby={buyIsOff ? offId : undefined}
        >
          Review order
        </Button>
      </div>
    </form>
  );
}
