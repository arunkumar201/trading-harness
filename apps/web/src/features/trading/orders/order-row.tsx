import { memo, type Ref } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { useCancelOrder } from "@/api/queries";
import { useApi } from "@/api/context";
import { useRefusal } from "@/api/roles";
import type { OrderView } from "@/api/types";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { formatDate, formatDateTime, formatInr, formatPrice, formatQuantity } from "@/lib/format";
import { canCancel, orderName, SIDE_WORD, statusWord } from "@/lib/order-words";
import { cn } from "@/lib/utils";

export const OrderRow = memo(function OrderRow({
  order,
  index,
  rowRef,
}: {
  order: OrderView;
  /** Its place in the whole list, which can have more rows than are drawn. */
  index: number;
  rowRef: Ref<HTMLTableRowElement> | undefined;
}) {
  // The backend tries a waiting order at a close. The sample tries it at every price.
  const triedAtClose = useApi().kind === "api";
  const note =
    order.reason ?? (triedAtClose && canCancel(order) ? "Tried at the next close" : null);
  return (
    <tr ref={rowRef} data-index={index} aria-rowindex={index + 2}>
      <td className="hidden text-muted-foreground @md:table-cell">
        <time dateTime={order.placed_at} title={`${formatDate(order.placed_at)} IST`}>
          {formatDateTime(order.placed_at)}
        </time>
      </td>
      <td className="py-1 whitespace-normal!">
        <SymbolName symbol={order.symbol} className="font-medium" />
        <span className="block min-w-28 text-xs text-muted-foreground @2xl:hidden">
          {SIDE_WORD[order.side]} {quantityText(order)}, {order.order_type}
        </span>
        <span className="block text-xs text-muted-foreground @lg:hidden">
          {order.order_type !== "MARKET" && `At ${priceText(order)}. `}
          <span className="inline-block @md:hidden">{formatDateTime(order.placed_at)}</span>
        </span>
      </td>
      <td className="hidden @2xl:table-cell">{SIDE_WORD[order.side]}</td>
      <td className="hidden @2xl:table-cell">{order.order_type}</td>
      <td className="num hidden @2xl:table-cell">{quantityText(order)}</td>
      <td className="num hidden @lg:table-cell">{priceText(order)}</td>
      <td className="num hidden @md:table-cell">{formatPrice(order.average_price)}</td>
      <td className="num hidden @3xl:table-cell">
        {formatInr(order.average_price === null ? null : order.charges)}
      </td>
      <td className="py-1 whitespace-normal!">
        <span className={cn(order.status === "REJECTED" && "text-destructive")}>
          {statusWord(order)}
        </span>
        {note && <span className="block min-w-24 text-xs text-muted-foreground">{note}</span>}
      </td>
      <td className="num">{canCancel(order) && <CancelButton order={order} />}</td>
    </tr>
  );
});

function CancelButton({ order }: { order: OrderView }) {
  const cancel = useCancelOrder();
  // The panel says why, once for all rows.
  if (useRefusal("trader", "Cancelling orders")) return null;
  return (
    <Button
      variant="outline"
      size="xs"
      disabled={cancel.isPending}
      aria-label={`${cancel.isPending ? "Cancelling" : "Cancel"} ${orderName(order)}`}
      onClick={() =>
        // Not mutate's onError: that is skipped when the order fills first and this button goes away.
        cancel.mutateAsync(order.id).catch((error: unknown) =>
          toast.error(`Could not cancel ${orderName(order)}`, {
            description: errorMessage(error),
          }),
        )
      }
    >
      {cancel.isPending ? "Cancelling" : "Cancel"}
    </Button>
  );
}

function quantityText({ status, filled_quantity, quantity }: OrderView): string {
  const total = formatQuantity(quantity);
  return status === "PARTIAL" ? `${formatQuantity(filled_quantity)} of ${total}` : total;
}

/** The limit price, the trigger price, or both. A market order has neither. */
function priceText({ price, trigger_price }: OrderView): string {
  if (trigger_price === null) return formatPrice(price);
  const trigger = `${formatPrice(trigger_price)} trigger`;
  return price === null ? trigger : `${formatPrice(price)}, ${trigger}`;
}
