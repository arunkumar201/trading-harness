import type { MarketOverview, MarketRegime, Mover } from "@/api/types";
import { SymbolName } from "@/components/symbol-name";
import { formatPercent, formatPrice, formatQuantity } from "@/lib/format";

import { Change, type Column, Stats, Table } from "./parts";

const REGIMES: Record<MarketRegime["state"], string> = {
  bullish: "Rising",
  bearish: "Falling",
  sideways: "Sideways",
  volatile: "Volatile",
  unknown: "Not known",
};

const SECTORS: readonly Column<MarketOverview["sectors"][number]>[] = [
  { head: "Sector", cell: ({ sector }) => sector },
  { head: "Stocks", cell: ({ members }) => members, isNumber: true },
  {
    head: "Change",
    cell: ({ change_pct }) => <Change value={change_pct} />,
    isNumber: true,
  },
];

type Moved = Mover & { side: string };
const MOVERS: readonly Column<Moved>[] = [
  {
    head: "Biggest moves",
    cell: ({ symbol }) => <SymbolName symbol={symbol} className="font-medium" />,
  },
  { head: "Close", cell: ({ close }) => formatPrice(close), isNumber: true },
  {
    head: "Change",
    cell: ({ change_pct }) => <Change value={change_pct} />,
    isNumber: true,
  },
];

export function MarketView({ data }: { data: MarketOverview }) {
  const { advances, declines, unchanged } = data.breadth;
  const all = Math.max(advances + declines + unchanged, 1);
  const movers: Moved[] = [
    ...data.movers.gainers.slice(0, 5).map((mover) => ({ ...mover, side: "Up" })),
    ...data.movers.losers.slice(0, 5).map((mover) => ({ ...mover, side: "Down" })),
  ];
  return (
    <>
      <div className="px-3 py-2.5">
        <div className="flex justify-between text-xs">
          <span className="font-medium text-up">{formatQuantity(advances)} up</span>
          <span className="text-muted-foreground">{formatQuantity(unchanged)} unchanged</span>
          <span className="font-medium text-down">{formatQuantity(declines)} down</span>
        </div>
        {/* The words above say the same. */}
        <div aria-hidden className="mt-1.5 flex h-1.5 gap-0.5 overflow-hidden rounded-sm bg-muted">
          <div className="bg-up" style={{ width: `${(advances / all) * 100}%` }} />
          <div className="ml-auto bg-down" style={{ width: `${(declines / all) * 100}%` }} />
        </div>
      </div>
      <div className="grid border-t @xl:grid-cols-2 @xl:divide-x">
        <Table
          label="Sectors"
          rows={data.sectors}
          rowKey={({ sector }) => sector}
          columns={SECTORS}
        />
        <Table
          label="Biggest moves"
          rows={movers}
          rowKey={({ symbol, side }) => `${side} ${symbol}`}
          columns={MOVERS}
        />
      </div>
    </>
  );
}

interface SectorStock {
  symbol: string;
  name: string;
  close: number | null;
  change_pct: number | null;
}
const SECTOR_STOCKS: readonly Column<SectorStock>[] = [
  { head: "Stock", cell: ({ symbol }) => <SymbolName symbol={symbol} className="font-medium" /> },
  { head: "Name", cell: ({ name }) => name },
  { head: "Last close", cell: ({ close }) => formatPrice(close), isNumber: true },
  { head: "Change", cell: ({ change_pct }) => <Change value={change_pct} />, isNumber: true },
];

/** The strongest move first. A stock without a known one comes last. */
export function SectorView({ rows }: { rows: readonly SectorStock[] }) {
  const sorted = rows.toSorted((a, b) => (b.change_pct ?? -Infinity) - (a.change_pct ?? -Infinity));
  return (
    <Table
      label="Stocks of the sector"
      rows={sorted}
      rowKey={({ symbol }) => symbol}
      columns={SECTOR_STOCKS}
    />
  );
}

const share = (value: number | null) => formatPercent(value, { signed: false });

export function RegimeView({ data }: { data: MarketRegime }) {
  return (
    <Stats
      items={[
        ["State", REGIMES[data.state]],
        ["Against its 100-session average", <Change key="trend" value={data.trend_pct} />],
        ["Daily volatility", share(data.volatility_pct)],
        ["Usual volatility", share(data.usual_volatility_pct)],
      ]}
    />
  );
}
