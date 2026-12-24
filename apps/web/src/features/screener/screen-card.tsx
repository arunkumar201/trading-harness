import { Button } from "@/components/ui/button";
import { SymbolName } from "@/components/symbol-name";
import { Table, type Column } from "@/features/chat/cards/parts";
import { formatPrice, formatQuantity } from "@/lib/format";
import { useIntents } from "@/workspace/preferences";

import { COLUMNS } from "./columns";
import { PRESETS, toItem, type ScreenerItem } from "./screen";
import type { screenResult } from "./screen-result";
import { useScreen } from "./url-params";

const STOCK: readonly Column<ScreenerItem>[] = [
  { head: "Stock", cell: ({ symbol }) => <SymbolName symbol={symbol} className="font-medium" /> },
  // Not the live one: the filters go by this.
  { head: "Close", cell: ({ last }) => formatPrice(last), isNumber: true },
];

/** The filters that a sentence became. A press opens them in the screener, to change or to save. */
export function ScreenCard({ data }: { data: ReturnType<typeof screenResult> }) {
  const { filters, sort, matches, total, rows } = data;
  const { change } = useScreen();
  const openPanel = useIntents((state) => state.openPanel);
  const presets = PRESETS.filter(({ id }) => filters.presets.includes(id));
  const text = filters.text.trim();
  const words = [
    ...(text ? [`Name has “${text}”`] : []),
    ...(filters.sector ? [filters.sector] : []),
    ...presets.map(({ label }) => label),
  ];
  // The figures that the filters read, so that a person can check them.
  const figures = new Set(["change_pct", ...presets.map((preset) => preset.sort.key)]);
  const columns: readonly Column<ScreenerItem>[] = [
    ...STOCK,
    ...COLUMNS.filter(({ key }) => figures.has(key)).map(({ label, cell }) => ({
      head: label,
      cell,
      isNumber: true,
    })),
  ];
  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5 px-3 py-2">
        <ul aria-label="Filters" className="flex min-w-0 flex-1 flex-wrap gap-1.5">
          {words.map((word) => (
            <li key={word} className="rounded-sm border bg-muted px-2 py-0.5 text-xs">
              {word}
            </li>
          ))}
        </ul>
        <Button
          size="xs"
          variant="outline"
          onClick={() => {
            change({ ...filters, exchange: "NSE" }, sort);
            openPanel("screener");
          }}
        >
          Open in the screener
        </Button>
      </div>
      <p className="border-t px-3 py-1.5 text-xs">
        {formatQuantity(matches)} of {formatQuantity(total)} stocks match
        {matches > rows.length && `. These are the first ${rows.length}`}
      </p>
      {rows.length > 0 && (
        <Table
          label="Stocks that match"
          rows={rows.map(toItem)}
          rowKey={({ symbol }) => symbol}
          columns={columns}
        />
      )}
    </>
  );
}
