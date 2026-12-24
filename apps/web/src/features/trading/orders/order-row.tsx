import { PanelRightOpenIcon } from "lucide-react";
import { memo, useState, type Ref } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { useCancelOrder } from "@/api/queries";
import { useApi } from "@/api/context";
import { useRefusal } from "@/api/roles";
import type { OrderView } from "@/api/types";
import { SymbolName } from "@/components/symbol-name";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatDateTime, formatInr, formatPrice, formatQuantity } from "@/lib/format";
import { canCancel, orderName, sessionText, SIDE_WORD, statusWord } from "@/lib/order-words";
import { toNumber } from "@/lib/money";
import { openDrawer } from "@/workspace/drawer-store";
import { useIntents } from "@/workspace/preferences";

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
  // The sample in the browser tries it at every price, and names no session.
  const triedAtClose = useApi().kind === "api";
  const note =
    order.reason ??
    sessionText(order) ??
    (triedAtClose && canCancel(order) ? "Tried at the next close" : null);
  const statusVariant =
    order.status === "COMPLETE"
      ? "up"
      : order.status === "REJECTED"
        ? "down"
        : order.status === "OPEN" || order.status === "PARTIAL"
          ? "warning"
          : "secondary";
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
        <Badge variant={statusVariant} className="h-5 px-1.5 text-2xs font-medium">
          {statusWord(order)}
        </Badge>
        {note && (
          <span className="mt-0.5 block min-w-24 text-xs text-muted-foreground">{note}</span>
        )}
      </td>
      <td className="num">
        <span className="inline-flex items-center gap-1">
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label={`Inspect ${orderName(order)}`}
            title="Inspect order details"
            onClick={() => openDrawer("order", order.id)}
            className="text-muted-foreground"
          >
            <PanelRightOpenIcon />
          </Button>
          {canCancel(order) && <OrderButtons order={order} />}
        </span>
      </td>
    </tr>
  );
});

/** What a press asked for: only a cancel, or a cancel with the order back in the ticket. */
type Asked = "cancel" | "change";

function OrderButtons({ order }: { order: OrderView }) {
  const cancel = useCancelOrder();
  const openTicket = useIntents((state) => state.openTicket);
  const [asked, setAsked] = useState<Asked>("cancel");
  // The panel says why, once for all rows.
  if (useRefusal("trader", "Cancelling orders")) return null;

  const press = async (what: Asked) => {
    setAsked(what);
    try {
      // Awaited here and not in mutate's callbacks: those are skipped when this row goes away.
      const after = await cancel.mutateAsync(order.id);
      if (what === "cancel") return;
      const left = after.quantity - after.filled_quantity;
      if (after.status !== "CANCELLED" || left <= 0) {
        toast.warning(`${orderName(order)} can no longer be changed`, {
          description: "It may have filled meanwhile. Check Orders.",
        });
        return;
      }
      openTicket({
        symbol: order.symbol,
        side: order.side,
        type: order.order_type,
        quantity: left,
        ...(order.price !== null && { price: toNumber(order.price) }),
        ...(order.trigger_price !== null && { trigger: toNumber(order.trigger_price) }),
      });
      toast(`Cancelled ${orderName(order)}`, {
        description: "Its details are in the ticket. Nothing is placed until you review it.",
        // At the foot of a phone it would cover the button that comes next.
        position: "top-center",
      });
    } catch (error) {
      toast.error(`Could not cancel ${orderName(order)}`, { description: errorMessage(error) });
    }
  };

  return (
    <span className="inline-flex gap-1">
      <Button
        variant="outline"
        size="xs"
        disabled={cancel.isPending}
        title="Cancels this order and puts it back in the ticket"
        aria-label={`Change ${orderName(order)}. This cancels it first`}
        onClick={() => void press("change")}
      >
        {cancel.isPending && asked === "change" ? "Changing" : "Change"}
      </Button>
      <Button
        variant="outline"
        size="xs"
        disabled={cancel.isPending}
        aria-label={`${cancel.isPending ? "Cancelling" : "Cancel"} ${orderName(order)}`}
        onClick={() => void press("cancel")}
      >
        {cancel.isPending && asked === "cancel" ? "Cancelling" : "Cancel"}
      </Button>
    </span>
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
