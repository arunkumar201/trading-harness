import type { OrderView } from "@/api/types";
import { csvTime, csvTimeTitle, type Column } from "@/lib/csv";
import { exchangeOf, tickerOf } from "@/lib/instrument";
import { sessionText, SIDE_WORD, statusWord } from "@/lib/order-words";

const columnsFor = (isMixed: boolean): readonly Column<OrderView>[] => {
  const unit = isMixed ? "" : " (INR)";
  return [
    { title: csvTimeTitle("Placed"), value: ({ placed_at }) => csvTime(placed_at) },
    { title: "Symbol", value: ({ symbol }) => tickerOf(symbol) },
    { title: "Exchange", value: ({ symbol }) => exchangeOf(symbol) },
    ...(isMixed ? [{ title: "Currency", value: ({ currency }: OrderView) => currency }] : []),
    { title: "Side", value: ({ side }) => SIDE_WORD[side] },
    { title: "Type", value: ({ order_type }) => order_type },
    { title: "Quantity", value: ({ quantity }) => quantity },
    { title: "Filled quantity", value: ({ filled_quantity }) => filled_quantity },
    { title: `Limit price${unit}`, value: ({ price }) => price },
    { title: `Trigger price${unit}`, value: ({ trigger_price }) => trigger_price },
    { title: `Average fill${unit}`, value: ({ average_price }) => average_price },
    { title: `Charges${unit}`, value: ({ charges }) => charges },
    { title: "Status", value: statusWord },
    { title: "Reason", value: ({ reason }) => reason },
    { title: csvTimeTitle("Filled"), value: ({ filled_at }) => csvTime(filled_at) },
    { title: "Session", value: (order) => sessionText(order) },
    { title: "Order id", value: ({ id }) => id },
    { title: "Money", value: () => "Paper" },
  ];
};

/** The last column says on every row that no real money moved, wherever the file goes. */
export const ORDER_COLUMNS = columnsFor(false);
/** For an account with several currencies: each row names its own. */
export const MIXED_ORDER_COLUMNS = columnsFor(true);
