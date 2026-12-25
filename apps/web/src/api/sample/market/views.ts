import type { MarketOverview, MarketRegime, Mover, ScreenerData, ScreenerRow } from "../../types";
import { rsi, sma } from "@/lib/indicators";
import { at, toRupees } from "../money";
import { sampleMeta } from "../meta";
import type { SampleMarket } from "./market";
import { createRandom } from "./random";
import { regimeOf } from "./regime";
import { isoDate } from "./session";

const YEAR = 252;
const USUAL_SESSIONS = 20;
const MOVERS = 5;
const SPARK = 24;

export const changePct = (last: number, previous: number): number =>
  ((last - previous) / previous) * 100;

const mean = (values: readonly number[]): number =>
  values.reduce((sum, value) => sum + value, 0) / values.length;

/**
 * Market-wide views. What depends on finished days is worked out once a session, and what depends on
 * live prices is a small sum per symbol, kept for a second. The overview counts companies, so a stock
 * on two exchanges counts once. The screener has a row for each listing.
 */
export class MarketViews {
  private readonly market: SampleMarket;
  private readonly now: () => number;
  private readonly cache = new Map<string, { key: string; value: unknown }>();

  constructor(market: SampleMarket, now: () => number) {
    this.market = market;
    this.now = now;
  }

  screener(): ScreenerData {
    return this.live("screener", () => ({
      rows: this.market.instruments.map(({ symbol, name, sector }) => {
        const quote = this.market.quote(symbol);
        const past = this.yearOf(symbol);
        const closes = [...past.closes, quote.last];
        return {
          symbol,
          name,
          sector,
          last: quote.last,
          change_pct: changePct(quote.last, quote.prev_close),
          volume: quote.volume,
          volume_ratio:
            quote.volume /
            mean(Array.from(this.market.daily(symbol).volume.slice(-USUAL_SESSIONS))),
          delivery_pct: this.madeUp(`delivery ${symbol}`, 20, 80),
          rsi_14: rsi(closes, 14).at(-1) ?? null,
          sma_50: sma(closes.slice(-50), 50).at(-1) ?? null,
          high_52w: Math.max(past.high, quote.high),
          low_52w: Math.min(past.low, quote.low),
        } satisfies ScreenerRow;
      }),
      flows: {
        fii_net_cr: this.madeUp("fii", -4000, 4000),
        dii_net_cr: this.madeUp("dii", -4000, 4000),
      },
      meta: sampleMeta(this.market.session),
    }));
  }

  overview(): MarketOverview {
    return this.live("overview", () => {
      const movers = this.market.companies.map((instrument) => this.mover(instrument));
      const ranked = [...movers].sort((a, b) => b.change_pct - a.change_pct);
      const sectors = new Map<string, number[]>();
      movers.forEach((mover, i) => {
        const sector = this.market.companies[i]?.sector ?? "Other";
        sectors.set(sector, [...(sectors.get(sector) ?? []), mover.change_pct]);
      });
      return {
        meta: sampleMeta(this.market.session),
        breadth: {
          advances: movers.filter((mover) => mover.change_pct > 0).length,
          declines: movers.filter((mover) => mover.change_pct < 0).length,
          unchanged: movers.filter((mover) => mover.change_pct === 0).length,
        },
        sectors: [...sectors]
          .map(([sector, changes]) => ({
            sector,
            change_pct: mean(changes),
            members: changes.length,
          }))
          .sort((a, b) => b.change_pct - a.change_pct),
        movers: {
          gainers: ranked.filter((mover) => mover.change_pct > 0).slice(0, MOVERS),
          losers: ranked
            .filter((mover) => mover.change_pct < 0)
            .toReversed()
            .slice(0, MOVERS),
        },
        index: { name: `Sample ${movers.length} index`, points: this.index() },
      };
    });
  }

  regime(): MarketRegime {
    const { index, meta } = this.overview();
    return {
      ...regimeOf(index.points.map(({ value }) => value)),
      index: index.name,
      members: this.market.companies.length,
      meta,
    };
  }

  private mover({ symbol, name }: { symbol: string; name: string }): Mover {
    const { last, prev_close } = this.market.quote(symbol);
    return {
      symbol,
      name,
      close: last,
      change_pct: changePct(last, prev_close),
      spark: [...this.yearOf(symbol).closes.slice(1 - SPARK), last],
    };
  }

  /** Every symbol counts the same, and the index stands at 1000 a year ago. */
  private index(): { date: string; value: number }[] {
    const past = this.daily("index", () => {
      const all = this.market.companies.map(({ symbol }) => this.yearOf(symbol).closes);
      return Array.from(this.market.days.slice(-YEAR), (day, i) => ({
        date: isoDate(day),
        value: 1000 * mean(all.map((closes) => (closes[i] ?? 0) / (closes[0] ?? 1))),
      }));
    });
    const now = mean(
      this.market.companies.map(
        ({ symbol }) =>
          this.market.quote(symbol).last / (this.yearOf(symbol).closes[0] ?? Number.NaN),
      ),
    );
    return [...past, { date: isoDate(this.market.session), value: 1000 * now }];
  }

  /** The same for a name all session long. */
  private madeUp(name: string, low: number, high: number): number {
    return low + (high - low) * createRandom(name, this.market.session).next();
  }

  private yearOf(symbol: string): { closes: number[]; high: number; low: number } {
    return this.daily(`year ${symbol}`, () => {
      const series = this.market.daily(symbol);
      // The live session is the 252nd day of the 52 weeks.
      const from = Math.max(0, series.close.length - YEAR + 1);
      let high = 0;
      let low = Infinity;
      for (let i = from; i < series.close.length; i++) {
        high = Math.max(high, at(series.high, i));
        low = Math.min(low, at(series.low, i));
      }
      return {
        closes: Array.from(series.close.slice(-YEAR), toRupees),
        high: toRupees(high),
        low: toRupees(low),
      };
    });
  }

  private daily<T>(name: string, build: () => T): T {
    return this.cached(name, String(this.market.session), build);
  }

  private live<T>(name: string, build: () => T): T {
    return this.cached(name, `${this.market.session} ${Math.floor(this.now() / 1000)}`, build);
  }

  private cached<T>(name: string, key: string, build: () => T): T {
    const hit = this.cache.get(name);
    if (hit?.key === key) return hit.value as T;
    const value = build();
    this.cache.set(name, { key, value });
    return value;
  }
}
