import { type SubmitEvent, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { useAccount, useModifyOrder } from "@/api/queries";
import type { AccountSnapshot, OrderChange, OrderView } from "@/api/types";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { currencySign } from "@/lib/format";
import { exchangeOf } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
import { orderName } from "@/lib/order-words";
import { nearestPrice, tickSize } from "@/lib/tick";

import {
  type Draft,
  draftFrom,
  needsPrice,
  needsTrigger,
  parsePrice,
  parseQuantity,
  toOrder,
} from "../ticket/draft";
import { NumberField } from "../ticket/fields";
import { validate } from "../ticket/order-rules";

/** Another quantity or price for a waiting order, in one step: it never leaves the list. */
export function ChangeOrder({ order, onClose }: { order: OrderView; onClose: () => void }) {
  const { data: account } = useAccount();
  const { mutateAsync, isPending } = useModifyOrder();
  const [start] = useState(() => draftOf(order));
  const [draft, setDraft] = useState(start);
  const [checked, setChecked] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const errors =
    checked && account ? validate(order.symbol, draft, without(account, order), null) : {};

  const put = (part: Partial<Draft>) => {
    setDraft({ ...draft, ...part });
    setError(null);
  };
  const stepPrice = (field: "price" | "trigger", direction: 1 | -1) => {
    const now = parsePrice(draft[field]);
    const least = toNumber(account?.limits.tick_size ?? "0");
    const step = tickSize(now, exchangeOf(order.symbol), least);
    put({ [field]: nearestPrice((now ?? 0) + direction * step, step).toFixed(2) });
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isPending || !account) return;
    setChecked(true);
    if (Object.keys(validate(order.symbol, draft, without(account, order), null)).length) return;
    const change = changeOf(order, start, draft);
    if (!Object.keys(change).length) return onClose();
    setError(null);
    try {
      const changed = await mutateAsync({ id: order.id, change });
      toast.success(`Changed to ${orderName(changed)}`);
      onClose();
    } catch (failure) {
      setError(failure);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !isPending && onClose()}>
      <DialogContent className="sm:max-w-sm">
        <form className="contents" noValidate onSubmit={(event) => void submit(event)}>
          <DialogHeader>
            <DialogTitle>Change {orderName(order)}</DialogTitle>
            <DialogDescription>
              The risk limits are checked again. If they refuse it, the order waits on as it is.
            </DialogDescription>
          </DialogHeader>
          <NumberField
            label="Quantity"
            unit="shares"
            inputMode="numeric"
            value={draft.quantity}
            error={errors.quantity}
            onChange={(quantity) => put({ quantity })}
            onStep={(direction) =>
              put({
                quantity: String(Math.max(1, (parseQuantity(draft.quantity) ?? 0) + direction)),
              })
            }
          />
          {needsTrigger(order.order_type) && (
            <NumberField
              label="Trigger price"
              unit={`${currencySign(order.currency)} a share`}
              inputMode="decimal"
              value={draft.trigger}
              error={errors.trigger}
              onChange={(trigger) => put({ trigger })}
              onStep={(direction) => stepPrice("trigger", direction)}
            />
          )}
          {needsPrice(order.order_type) && (
            <NumberField
              label="Limit price"
              unit={`${currencySign(order.currency)} a share`}
              inputMode="decimal"
              value={draft.price}
              error={errors.price}
              onChange={(price) => put({ price })}
              onStep={(direction) => stepPrice("price", direction)}
            />
          )}
          {error !== null && (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(error)}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={isPending} onClick={onClose}>
              Go back
            </Button>
            <Button type="submit" disabled={isPending || !account}>
              {isPending ? "Changing" : "Change order"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

const draftOf = (order: OrderView): Draft =>
  draftFrom(
    {
      side: order.side,
      type: order.order_type,
      quantity: order.quantity,
      ...(order.price !== null && { price: toNumber(order.price) }),
      ...(order.trigger_price !== null && { trigger: toNumber(order.trigger_price) }),
    },
    exchangeOf(order.symbol),
  );

/** Only what the person changed, so that an untouched price is not sent back rounded. */
function changeOf(order: OrderView, start: Draft, draft: Draft): OrderChange {
  const { quantity, price, trigger_price } = toOrder(order.symbol, draft);
  return {
    ...(quantity !== order.quantity && { quantity }),
    ...(draft.price !== start.price && price !== null && { price }),
    ...(draft.trigger !== start.trigger && trigger_price !== null && { trigger_price }),
  };
}

/** The account as if the order wasn't there, so that it doesn't count against itself. */
function without(account: AccountSnapshot, order: OrderView): AccountSnapshot {
  const back = order.side === "SELL" ? order.quantity - order.filled_quantity : 0;
  return {
    ...account,
    orders: account.orders.filter(({ id }) => id !== order.id),
    positions: account.positions.map((position) =>
      position.symbol === order.symbol
        ? { ...position, sellable_quantity: position.sellable_quantity + back }
        : position,
    ),
  };
}
