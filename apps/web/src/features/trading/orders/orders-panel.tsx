import { useQueryState } from "nuqs";
import { useMemo, useState } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useAccount, useOrderHistory } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { AccountSnapshot, OrderView } from "@/api/types";
import { ExportButton, readPages } from "@/components/export-button";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SpacerRow } from "@/components/spacer-row";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { useRowWindow } from "@/components/use-row-window";
import { zoneTitle } from "@/lib/display";
import { formatDateTime, formatQuantity } from "@/lib/format";
import { isWaiting } from "@/lib/order-words";

import { ORDER_FILTERS, ORDERS_PARAM, type OrderFilter } from "../url-params";
import { allOrders } from "./all-orders";
import { ChangeOrder } from "./change-order";
import { MIXED_ORDER_COLUMNS, ORDER_COLUMNS } from "./order-csv";
import { OrderRow } from "./order-row";

const ROW_HEIGHT = 48;
const SCROLL_AREA =
  "min-h-0 flex-1 overflow-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring";

const FILTERS: Record<
  OrderFilter,
  { label: string; empty: string; keep: (order: OrderView) => boolean }
> = {
  all: { label: "All", empty: "No orders yet", keep: () => true },
  waiting: {
    label: "Waiting",
    empty: "No orders are waiting",
    keep: (order) => isWaiting(order.status),
  },
  done: {
    label: "Done",
    empty: "No orders are done yet",
    keep: (order) => !isWaiting(order.status),
  },
};

const selectOrders = (account: AccountSnapshot) => account.orders;
const selectMixed = (account: AccountSnapshot) => account.total !== null;
const selectReset = (account: AccountSnapshot) => account.reset_at ?? null;

export function OrdersPanel() {
  const api = useApi();
  const { data: live, isError, isRefetchError, error, refetch } = useAccount(selectOrders);
  const { data: resetAt } = useAccount(selectReset);
  const { data: isMixed } = useAccount(selectMixed);
  const history = useOrderHistory();
  const [filter, setFilter] = useQueryState("orders", ORDERS_PARAM);
  const refusal = useRefusal("trader", "Cancelling orders");
  // Kept here and not in its row, which goes away when the order fills meanwhile.
  const [changing, setChanging] = useState<OrderView | null>(null);
  const pages = history.data?.pages;
  const orders = useMemo(() => live && allOrders(live, pages), [live, pages]);
  if (!orders) {
    if (isError) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading orders" />;
  }

  const { keep, empty } = FILTERS[filter];
  const shown = orders.filter(keep);
  // The account carries every waiting order, so only the other lists can have more.
  const hasMore = (name: OrderFilter) => name !== "waiting" && history.hasNextPage;
  const loadAll = async () => {
    const { rows, isWhole } = await readPages(async (cursor: string | null) => {
      const page = await api.getOrders(cursor);
      return { rows: page.orders, next: page.next_cursor };
    });
    return { rows: allOrders(live ?? [], [{ orders: rows }]).filter(keep), isWhole };
  };
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b px-1.5 py-0.5">
        <ToggleGroup
          type="single"
          size="sm"
          spacing={1}
          aria-label="Which orders to show"
          value={filter}
          onValueChange={(value) => {
            const next = ORDER_FILTERS.find((item) => item === value);
            if (next) void setFilter(next);
          }}
        >
          {ORDER_FILTERS.map((name) => (
            <ToggleGroupItem
              key={name}
              value={name}
              className="h-6 px-2 text-xs text-muted-foreground"
            >
              {FILTERS[name].label} {formatQuantity(orders.filter(FILTERS[name].keep).length)}
              {hasMore(name) && "+"}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <span className="flex items-center gap-1">
          <ExportButton
            what={filter === "all" ? "orders" : `${filter} orders`}
            fileName={filter === "all" ? "orders" : `orders-${filter}`}
            columns={isMixed ? MIXED_ORDER_COLUMNS : ORDER_COLUMNS}
            load={loadAll}
            disabled={!shown.length && !hasMore(filter)}
          />
        </span>
      </div>
      {isRefetchError && (
        <p role="alert" className="border-b px-2.5 py-1 text-xs text-destructive">
          Last refresh failed. The orders below are from earlier.
        </p>
      )}
      {resetAt && (
        <p className="border-b px-2.5 py-1 text-xs text-muted-foreground">
          The account was reset on {formatDateTime(resetAt)}. Orders placed before that are only
          kept as a record.
        </p>
      )}
      {refusal && orders.some((order) => isWaiting(order.status)) && (
        <p className="border-b px-2.5 py-1 text-xs text-muted-foreground">{refusal}</p>
      )}
      {shown.length ? (
        <OrdersTable orders={shown} onChange={setChanging} />
      ) : (
        <div className="min-h-0 flex-1">
          <EmptyState title={empty}>
            {orders.length === 0 && "Place one with the order ticket. It will show here."}
          </EmptyState>
        </div>
      )}
      {(hasMore(filter) || history.isError) && <Older history={history} count={orders.length} />}
      {changing && (
        <ChangeOrder key={changing.id} order={changing} onClose={() => setChanging(null)} />
      )}
    </div>
  );
}

/** Under the list and always in view, so that a short list never passes for the whole history. */
function Older({ history, count }: { history: ReturnType<typeof useOrderHistory>; count: number }) {
  const { isError, error, isFetchingNextPage, hasNextPage, fetchNextPage, refetch } = history;
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-t px-2.5 py-1 text-xs">
      {isError ? (
        <p role="alert" className="text-destructive">
          Older orders did not load. {errorMessage(error)}
        </p>
      ) : (
        <p role="status" className="text-muted-foreground">
          {isFetchingNextPage
            ? "Loading older orders"
            : `The newest ${formatQuantity(count)} orders are here.`}
        </p>
      )}
      <Button
        variant="outline"
        size="xs"
        aria-disabled={isFetchingNextPage}
        className="ml-auto aria-disabled:opacity-50"
        onClick={() => {
          if (!isFetchingNextPage) void (hasNextPage ? fetchNextPage() : refetch());
        }}
      >
        {isError ? "Try again" : "Show older orders"}
      </Button>
    </div>
  );
}

function OrdersTable({
  orders,
  onChange,
}: {
  orders: OrderView[];
  onChange: (order: OrderView) => void;
}) {
  const { scroller, indexes, before, after, measure } = useRowWindow(
    orders.length,
    ROW_HEIGHT,
    (index) => orders[index]?.id ?? index,
  );
  return (
    // A list of done orders has nothing in it that takes focus, so the scroll area must.
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div ref={scroller} role="region" aria-label="Order list" tabIndex={0} className={SCROLL_AREA}>
      <table className="data-table" aria-rowcount={orders.length + 1}>
        <caption className="sr-only">Paper orders, newest first</caption>
        <thead>
          <tr aria-rowindex={1}>
            <th scope="col" className="hidden @md:table-cell">
              Placed, {zoneTitle()}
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
              <span className="sr-only">Change or cancel</span>
            </th>
          </tr>
        </thead>
        <tbody>
          <SpacerRow height={before} />
          {indexes.map((index) => {
            const order = orders[index];
            return (
              order && (
                <OrderRow
                  key={order.id}
                  order={order}
                  index={index}
                  rowRef={measure}
                  onChange={onChange}
                />
              )
            );
          })}
          <SpacerRow height={after} />
        </tbody>
      </table>
    </div>
  );
}
