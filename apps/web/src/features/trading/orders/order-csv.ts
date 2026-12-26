import type { OrderView } from "@/api/types";
import { csvTime, csvTimeTitle, type Column } from "@/lib/csv";
import { exchangeOf, tickerOf } from "@/lib/instrument";
import { sessionText, SIDE_WORD, statusWord } from "@/lib/order-words";

/** The last column says on every row that no real money moved, wherever the file goes. */
export const ORDER_COLUMNS: readonly Column<OrderView>[] = [
  { title: csvTimeTitle("Placed"), value: ({ placed_at }) => csvTime(placed_at) },
  { title: "Symbol", value: ({ symbol }) => tickerOf(symbol) },
  { title: "Exchange", value: ({ symbol }) => exchangeOf(symbol) },
  { title: "Side", value: ({ side }) => SIDE_WORD[side] },
  { title: "Type", value: ({ order_type }) => order_type },
  { title: "Quantity", value: ({ quantity }) => quantity },
  { title: "Filled quantity", value: ({ filled_quantity }) => filled_quantity },
  { title: "Limit price (INR)", value: ({ price }) => price },
  { title: "Trigger price (INR)", value: ({ trigger_price }) => trigger_price },
  { title: "Average fill (INR)", value: ({ average_price }) => average_price },
  { title: "Charges (INR)", value: ({ charges }) => charges },
  { title: "Status", value: statusWord },
  { title: "Reason", value: ({ reason }) => reason },
  { title: csvTimeTitle("Filled"), value: ({ filled_at }) => csvTime(filled_at) },
  { title: "Session", value: (order) => sessionText(order) },
  { title: "Order id", value: ({ id }) => id },
  { title: "Money", value: () => "Paper" },
];
