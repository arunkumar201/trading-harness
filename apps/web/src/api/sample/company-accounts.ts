import { toKey } from "@/lib/instrument";

import type { AccountsPeriod, CompanyAccounts } from "../types";
import type { SampleMarket } from "./market/market";
import { createRandom } from "./market/random";
import { isoDate } from "./market/session";
import { toMoney } from "./money";

const PERIODS = 8;
const FIRST_YEAR = 2015;
/** Results come out some weeks after the period ends, at 17:30 IST. */
const DAYS_TO_PUBLISH = 35;
const DAY_MS = 86_400_000;
/** So that everyone sees once what a figure that nobody gave looks like. */
const WITHOUT_DEBT = "INFY";

const publishedAt = (end: string): string =>
  `${new Date(Date.parse(end) + DAYS_TO_PUBLISH * DAY_MS).toISOString().slice(0, 10)}T12:00:00Z`;

const share = (part: number, whole: number): string => (part / whole).toFixed(4);

const metaOf = (as_of: string | null): CompanyAccounts["meta"] => ({
  source: "Sample accounts (made up)",
  as_of,
  synthetic: true,
  issues: [],
});

interface Totals {
  sales: number;
  profit: number;
}

/** Drawn at random from the name of the stock. In hundredths of a crore, so that sums are exact. */
export function sampleCompanyAccounts(market: SampleMarket, ticker: string): CompanyAccounts {
  const today = isoDate(market.session);
  if (!market.has(toKey(ticker))) {
    const nothing = { basis: null, currency: null, unit: null, quarters: [], years: [] };
    return { symbol: ticker, ...nothing, meta: metaOf(null) };
  }
  const random = createRandom("accounts", ticker);
  const margin = 0.08 + random.next() * 0.14;
  let sales = Math.round(20_000 + random.next() * 180_000);
  let debt = Math.round(sales * 3 * random.next());
  let cash = Math.round(sales / 2);
  let equity = sales * 5;

  const quarters: AccountsPeriod[] = [];
  const years: AccountsPeriod[] = [];
  const past = new Map<string, number>();
  const add = (list: AccountsPeriod[], kind: string, end: string, now: Totals) => {
    const on = publishedAt(end);
    const before = past.get(`${kind} ${Number(end.slice(0, 4)) - 1}${end.slice(4)}`);
    past.set(`${kind} ${end}`, now.sales);
    if (on.slice(0, 10) > today) return;
    const published = { published_at: on, first_published_at: on };
    const hasDebt = ticker !== WITHOUT_DEBT;
    list.unshift({
      period_end: end,
      results: {
        ...published,
        sales: toMoney(now.sales),
        sales_growth: before === undefined ? null : share(now.sales - before, before),
        net_profit: toMoney(now.profit),
        net_margin: share(now.profit, now.sales),
      },
      balance: {
        ...published,
        debt: hasDebt ? toMoney(debt) : null,
        debt_to_equity: hasDebt ? share(debt, equity) : null,
        cash: toMoney(cash),
      },
    });
  };

  for (let year = FIRST_YEAR; year <= Number(today.slice(0, 4)); year += 1) {
    const total: Totals = { sales: 0, profit: 0 };
    for (const end of [`${year}-06-30`, `${year}-09-30`, `${year}-12-31`, `${year + 1}-03-31`]) {
      sales = Math.round(sales * (0.98 + random.next() * 0.07));
      const profit = Math.round(sales * margin * (0.75 + random.next() * 0.5));
      debt = Math.round(debt * (0.95 + random.next() * 0.08));
      cash = Math.round(cash * (0.95 + random.next() * 0.12));
      equity += profit;
      total.sales += sales;
      total.profit += profit;
      add(quarters, "quarter", end, { sales, profit });
    }
    add(years, "year", `${year + 1}-03-31`, total);
  }
  return {
    symbol: ticker,
    basis: "consolidated",
    currency: "INR",
    unit: "crore",
    quarters: quarters.slice(0, PERIODS),
    years: years.slice(0, PERIODS),
    meta: metaOf(quarters[0]?.results?.published_at ?? null),
  };
}
