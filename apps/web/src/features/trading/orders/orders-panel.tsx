import { useState } from "react";

import { useAccount } from "@/api/queries";
import type { AccountSnapshot, OrderView } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

import { isWaiting } from "@/lib/order-words";
import { OrderRow } from "./order-row";

const FILTERS = {
  all: { label: "All", empty: "No orders yet", keep: () => true },
  waiting: {
    label: "Waiting",
    empty: "No orders are waiting",
    keep: (order: OrderView) => isWaiting(order.status),
  },
  done: {
    label: "Done",
    empty: "No orders are done yet",
    keep: (order: OrderView) => !isWaiting(order.status),
  },
} as const;
type Filter = keyof typeof FILTERS;
const FILTER_NAMES = Object.keys(FILTERS) as Filter[];

const selectOrders = (account: AccountSnapshot) => account.orders;

export function OrdersPanel() {
  const { data: orders, isError, error, refetch } = useAccount(selectOrders);
  const [filter, setFilter] = useState<Filter>("all");
  if (!orders) {
    if (isError) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading orders" />;
  }

  const { keep, empty } = FILTERS[filter];
  // The backend sends the newest first.
  const shown = orders.filter(keep);
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between gap-2 border-b px-2.5 py-1">
        <ToggleGroup
          type="single"
          size="sm"
          spacing={1}
          aria-label="Which orders to show"
          value={filter}
          onValueChange={(next) => next && setFilter(next as Filter)}
        >
          {FILTER_NAMES.map((name) => (
            <ToggleGroupItem key={name} value={name} className="h-6 px-2 text-xs">
              {FILTERS[name].label} {orders.filter(FILTERS[name].keep).length}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <SampleBadge label="Paper money" />
      </div>
      {shown.length ? (
        <div className="min-h-0 flex-1 overflow-auto">
          <OrdersTable orders={shown} />
        </div>
      ) : (
        <EmptyState title={empty}>
          {orders.length === 0 && "Place one with the order ticket. It will show here."}
        </EmptyState>
      )}
    </div>
  );
}

function OrdersTable({ orders }: { orders: OrderView[] }) {
  return (
    <table className="data-table">
      <caption className="sr-only">Paper orders, newest first</caption>
      <thead>
        <tr>
          <th scope="col" className="hidden @md:table-cell">
            Time
          </th>
          <th scope="col">Symbol</th>
          <th scope="col" className="hidden @2xl:table-cell">
            Side
          </th>
          <th scope="col" className="hidden @2xl:table-cell">
            Type
          </th>
          <th scope="col" className="num hidden @2xl:table-cell">
            Quantity
          </th>
          <th scope="col" className="num hidden @lg:table-cell">
            Price
          </th>
          <th scope="col" className="num hidden @md:table-cell">
            Average fill
          </th>
          <th scope="col" className="num hidden @3xl:table-cell">
            Charges
          </th>
          <th scope="col">Status</th>
          <th scope="col">
            <span className="sr-only">Cancel</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {orders.map((order) => (
          <OrderRow key={order.id} order={order} />
        ))}
      </tbody>
    </table>
  );
}
